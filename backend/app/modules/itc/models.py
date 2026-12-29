"""Input tax credit (ITC) records (GST Phase 2, batch 1; docs/proposals/GST_PHASE_2.md section 12).

``ItcDocument`` is one supplier document of the credit register. The amount of its GST in each state is never stored: it
is the sum of its ``ItcEntry`` rows, which are only ever added (``engine.py``). ``Gstr2bDocument`` is what the portal
said, ``ItcMatch`` joins the two, and ``SupplierBill`` is the GST of a bill that is not a dealer purchase. Nothing here
moves money, stock or a dealer's balance.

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
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import AuditMixin, PKMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base
from app.modules.gst.document_models import GstDocument, _in
from app.modules.gst.triggers import changed, protect

_MONEY = Numeric(14, 2)
_RATE = Numeric(6, 3)
_ZERO = Decimal("0")
HEADS = ("cgst", "sgst", "igst")

# Where the GST of a document is. The first six are the approved states; ``REDUCED`` is what the supplier's credit notes
# took off, ``REMOVED`` what an amendment or cancellation of our own record took off.
PENDING, ELIGIBLE, CLAIMED = "pending", "eligible", "claimed"
BLOCKED, TEMPORARY, PERMANENT = "blocked", "temporarily_reversed", "permanently_reversed"
REDUCED, REMOVED = "reduced", "removed"
STATES = (PENDING, ELIGIBLE, CLAIMED, BLOCKED, TEMPORARY, PERMANENT, REDUCED, REMOVED)

# itc_entries.kind. A reason holds credit back without moving it: a document may have several at once.
MOVE, REASON = "move", "reason"
# itc_entries.status. Planned = decided, in a month that is not filed yet. Posted = final.
PLANNED, POSTED, WITHDRAWN = "planned", "posted", "withdrawn"

# itc_entries.cause
RECORDED, AMENDED, CONFIRMED, FILED_CLAIM = "recorded", "amended", "confirmed", "filed"
UNPAID, NOT_FILED, NOT_RECEIVED, MISTAKE = "unpaid_180", "supplier_not_filed", "not_received", "mistake"
CURED, NOTE, CORRECTION = "cured", "credit_note", "correction"
GIFT, PERSONAL, TIME_LIMIT, PLACE, RULE_BLOCKED, ON_THE_BILL, LOST_GOODS = (
    "gift", "personal", "time_limit", "place_of_supply", "blocked_by_law", "on_the_bill", "lost")
HOLDS = (UNPAID, NOT_FILED, NOT_RECEIVED, MISTAKE)                       # reasons that can be cured
FOR_GOOD = (GIFT, PERSONAL, TIME_LIMIT, PLACE, RULE_BLOCKED, ON_THE_BILL, MISTAKE)
CAUSES = tuple(dict.fromkeys((RECORDED, AMENDED, CONFIRMED, FILED_CLAIM, *HOLDS, CURED, NOTE, CORRECTION, *FOR_GOOD, LOST_GOODS)))

# itc_documents.route / status
OTHER, REVERSE = "other", "reverse_charge"
ACTIVE, CANCELLED = "active", "cancelled"
# supplier_bills
EXPENSE, ORDER, STOCK = "expense", "order", "stock"
YES, NO, PART = "yes", "no", "part"
# gstr2b_imports.status, gstr2b_documents.list
CURRENT, SUPERSEDED = "current", "superseded"
AVAILABLE, UNAVAILABLE, REJECTED, REVERSED = "available", "unavailable", "rejected", "reversed"
# itc_matches
LINKED, NOT_OURS, HOLD = "linked", "not_ours", "hold"
UNDONE = "undone"
EXACT, DIFFERENCE, PROBABLE, AMENDMENT, LATER, DUPLICATE = (
    "exact", "difference", "probable", "amended", "later", "duplicate")

_NOT_NEGATIVE = "cgst >= 0 AND sgst >= 0 AND igst >= 0"
_LOCAL_OR_NOT = "cgst = sgst AND (igst = 0 OR cgst = 0)"


class Created:
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    created_by: Mapped[int] = mapped_column(Integer, nullable=False)


class SupplierBill(PKMixin, TimestampMixin, AuditMixin, Base):
    """The GST bill of an expense, of pieces bought for an order, or of a Non-Tag Entry. An edit changes the row and
    raises its version (audited); once its GST is claimed it is locked."""

    __tablename__ = "supplier_bills"
    __table_args__ = (
        CheckConstraint(_in("kind", (EXPENSE, ORDER, STOCK)), name="kind_valid"),
        CheckConstraint("(kind = 'expense') = (expense_id IS NOT NULL) AND (kind = 'order') = (acquisition_id IS NOT NULL)",
                        name="source_matches_kind"),
        CheckConstraint(_in("status", (ACTIVE, CANCELLED)), name="status_valid"),
        CheckConstraint(_in("claim", (YES, NO, PART)), name="claim_valid"),
        CheckConstraint("trim(supplier_name) <> '' AND trim(invoice_no) <> ''", name="supplier_given"),
        CheckConstraint(f"taxable >= 0 AND total >= 0 AND rate >= 0 AND rate <= 100 AND {_NOT_NEGATIVE}",
                        name="amounts_not_negative"),
        CheckConstraint(_LOCAL_OR_NOT, name="tax_matches_supply"),
        CheckConstraint("round_off >= -1 AND round_off <= 1", name="round_off_small"),
        CheckConstraint("claim_cgst >= 0 AND claim_sgst >= 0 AND claim_igst >= 0 AND claim_cgst <= cgst AND "
                        "claim_sgst <= sgst AND claim_igst <= igst", name="claim_within_tax"),
        CheckConstraint("(reverse_charge_case = '') = (time_of_supply IS NULL)", name="reverse_charge_dated"),
        Index("ux_supplier_bills_expense", "expense_id", unique=True, sqlite_where=text("status = 'active'"),
              postgresql_where=text("status = 'active'")),
        Index("ux_supplier_bills_acquisition", "acquisition_id", unique=True, sqlite_where=text("status = 'active'"),
              postgresql_where=text("status = 'active'")),
        Index("ux_supplier_bills_invoice", "supplier_gstin", text("lower(invoice_no)"), "fy", unique=True,
              sqlite_where=text("status = 'active' AND supplier_gstin <> ''"),
              postgresql_where=text("status = 'active' AND supplier_gstin <> ''")),
    )

    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    expense_id: Mapped[int | None] = mapped_column(ForeignKey("expenses.id"), nullable=True)
    acquisition_id: Mapped[int | None] = mapped_column(ForeignKey("product_order_acquisitions.id"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    supplier_name: Mapped[str] = mapped_column(String(200), nullable=False)
    supplier_gstin: Mapped[str] = mapped_column(String(15), default="", server_default="", nullable=False)
    state_code: Mapped[str] = mapped_column(String(2), default="", server_default="", nullable=False)
    invoice_no: Mapped[str] = mapped_column(String(60), nullable=False)
    invoice_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    fy: Mapped[str] = mapped_column(String(4), nullable=False)
    hsn_code: Mapped[str] = mapped_column(String(8), default="", server_default="", nullable=False)
    taxable: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    rate: Mapped[Decimal] = mapped_column(_RATE, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    sgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    igst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    round_off: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    total: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)           # what the supplier is paid
    claim: Mapped[str] = mapped_column(String(4), nullable=False)
    claim_cgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    claim_sgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    claim_igst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    # Reverse charge: the case from GST Settings, the day the service was received and the time of supply worked out
    # from it (``reverse_charge.py``), with the rule that gave the date.
    reverse_charge_case: Mapped[str] = mapped_column(String(20), default="", server_default="", nullable=False)
    received_on: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    time_of_supply: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    time_rule: Mapped[str] = mapped_column(String(20), default="", server_default="", nullable=False)
    paid_on: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(10), default=ACTIVE, server_default=ACTIVE, nullable=False)


class ItcDocument(PKMixin, TimestampMixin, AuditMixin, Base):
    """One supplier document of the credit register."""

    __tablename__ = "itc_documents"
    __table_args__ = (
        CheckConstraint("(CASE WHEN purchase_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN dealer_transaction_id IS NULL THEN 0 "
                        "ELSE 1 END) + (CASE WHEN supplier_bill_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN credit_note_id IS "
                        "NULL THEN 0 ELSE 1 END) = 1", name="one_source"),
        CheckConstraint(_in("doc_type", ("INV", "CN", "DN")), name="doc_type_valid"),
        CheckConstraint(_in("route", (OTHER, REVERSE)), name="route_valid"),
        CheckConstraint(_in("status", (ACTIVE, CANCELLED)), name="status_valid"),
        CheckConstraint(f"taxable >= 0 AND {_NOT_NEGATIVE}", name="amounts_not_negative"),
        CheckConstraint("version >= 1", name="version_positive"),
        *(Index(f"ux_itc_documents_{c}", c, unique=True, sqlite_where=text("status = 'active'"),
                postgresql_where=text("status = 'active'"))
          for c in ("purchase_id", "dealer_transaction_id", "supplier_bill_id", "credit_note_id")),
        Index("ix_itc_documents_supplier", "supplier_gstin", "doc_key"),
        Index("ix_itc_documents_last_day_180", "last_day_180"),
        Index("ix_itc_documents_claim_limit", "claim_limit"),
    )

    purchase_id: Mapped[int | None] = mapped_column(ForeignKey("purchases.id"), nullable=True)
    dealer_transaction_id: Mapped[int | None] = mapped_column(ForeignKey("dealer_transactions.id"), nullable=True)
    supplier_bill_id: Mapped[int | None] = mapped_column(ForeignKey("supplier_bills.id"), nullable=True)
    credit_note_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_return_credit_notes.id"), nullable=True)
    dealer_id: Mapped[int | None] = mapped_column(ForeignKey("dealers.id"), nullable=True)
    doc_type: Mapped[str] = mapped_column(String(3), nullable=False)
    source_ref: Mapped[str] = mapped_column(String(40), default="", server_default="", nullable=False)  # our number
    entry_date: Mapped[dt.date] = mapped_column(Date, nullable=False)                                   # our date
    supplier_gstin: Mapped[str] = mapped_column(String(15), default="", server_default="", nullable=False)
    supplier_name: Mapped[str] = mapped_column(String(200), nullable=False)
    supplier_type: Mapped[str] = mapped_column(String(20), default="", server_default="", nullable=False)
    doc_no: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    doc_key: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    doc_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    fy: Mapped[str] = mapped_column(String(4), default="", server_default="", nullable=False)
    route: Mapped[str] = mapped_column(String(15), default=OTHER, server_default=OTHER, nullable=False)
    taxable: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    sgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    igst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    last_day_180: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    claim_limit: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    liability_period: Mapped[str | None] = mapped_column(String(7), nullable=True)       # reverse charge only
    before_erp: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default=ACTIVE, server_default=ACTIVE, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)


class ItcEntry(PKMixin, Created, Base):
    """One movement of GST between two states, or one reason that holds credit back. Never edited or deleted."""

    __tablename__ = "itc_entries"
    __table_args__ = (
        CheckConstraint(_in("kind", (MOVE, REASON)), name="kind_valid"),
        CheckConstraint(_in("from_state", STATES), name="from_state_valid"),
        CheckConstraint(_in("to_state", STATES), name="to_state_valid"),
        CheckConstraint(_in("cause", CAUSES), name="cause_valid"),
        CheckConstraint(_in("status", (PLANNED, POSTED, WITHDRAWN)), name="status_valid"),
        CheckConstraint("length(period) = 7", name="period_length"),
        CheckConstraint(_NOT_NEGATIVE, name="amounts_not_negative"),
        CheckConstraint("(kind = 'move' AND cgst + sgst + igst > 0 AND (from_state IS NULL OR from_state <> to_state)) OR "
                        "(kind = 'reason' AND from_state IS NULL AND to_state = 'temporarily_reversed')", name="kind_complete"),
        CheckConstraint("filing_id IS NULL OR status = 'posted'", name="filed_when_posted"),
        CheckConstraint("(interest IS NULL OR interest >= 0) AND (interest_proposed IS NULL OR interest_proposed >= 0)",
                        name="interest_not_negative"),
        Index("ix_itc_entries_document_id", "document_id"),
        Index("ix_itc_entries_period", "period", "status"),
        # A credit note lowers each part of an invoice's credit once.
        Index("ux_itc_entries_credit_note", "credit_note_id", "document_id", "from_state", "to_state", unique=True,
              sqlite_where=text("status <> 'withdrawn' AND credit_note_id IS NOT NULL"),
              postgresql_where=text("status <> 'withdrawn' AND credit_note_id IS NOT NULL")),
        Index("ux_itc_entries_reverses", "reverses_id", unique=True,
              sqlite_where=text("status <> 'withdrawn' AND reverses_id IS NOT NULL"),
              postgresql_where=text("status <> 'withdrawn' AND reverses_id IS NOT NULL")),
    )

    document_id: Mapped[int] = mapped_column(ForeignKey("itc_documents.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(6), default=MOVE, server_default=MOVE, nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    entry_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    from_state: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_state: Mapped[str] = mapped_column(String(20), nullable=False)
    cause: Mapped[str] = mapped_column(String(20), nullable=False)
    cgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    sgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    igst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    credit_note_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_return_credit_notes.id"), nullable=True)
    report_table: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    calculation: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    interest_proposed: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    interest: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)              # as reviewed by a person
    filing_id: Mapped[int | None] = mapped_column(ForeignKey("gst_period_filings.id"), nullable=True)
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("itc_entries.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default=POSTED, server_default=POSTED, nullable=False)


class Gstr2bImport(PKMixin, Created, Base):
    """One uploaded GSTR-2B of a month (all its parts). A newer one replaces it; it stays."""

    __tablename__ = "gstr2b_imports"
    __table_args__ = (
        CheckConstraint(_in("status", (CURRENT, SUPERSEDED)), name="status_valid"),
        CheckConstraint("length(period) = 7", name="period_length"),
        CheckConstraint("length(sha256) = 64", name="hash_length"),
        CheckConstraint("version >= 1 AND parts >= 1 AND document_count >= 0", name="counts_valid"),
        UniqueConstraint("sha256"),
        UniqueConstraint("period", "version"),
        Index("ux_gstr2b_imports_current", "period", unique=True, sqlite_where=text("status = 'current'"),
              postgresql_where=text("status = 'current'")),
    )

    period: Mapped[str] = mapped_column(String(7), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_key: Mapped[str] = mapped_column(String(255), nullable=False)
    format: Mapped[str] = mapped_column(String(10), default="json", server_default="json", nullable=False)
    layout: Mapped[str] = mapped_column(String(10), default="", server_default="", nullable=False)
    parts: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    generated_on: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    document_count: Mapped[int] = mapped_column(Integer, nullable=False)
    totals: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default=CURRENT, server_default=CURRENT, nullable=False)


class Gstr2bDocument(PKMixin, Base):
    """One document as the portal reported it. Never changed."""

    __tablename__ = "gstr2b_documents"
    __table_args__ = (
        CheckConstraint(_in("list", (AVAILABLE, UNAVAILABLE, REJECTED, REVERSED)), name="list_valid"),
        CheckConstraint(_in("doc_type", ("INV", "CN", "DN")), name="doc_type_valid"),
        CheckConstraint(f"taxable >= 0 AND value >= 0 AND cess >= 0 AND {_NOT_NEGATIVE}", name="amounts_not_negative"),
        UniqueConstraint("import_id", "line_no"),
        Index("ix_gstr2b_documents_supplier", "supplier_gstin", "doc_key"),
    )

    import_id: Mapped[int] = mapped_column(ForeignKey("gstr2b_imports.id"), nullable=False)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    section: Mapped[str] = mapped_column(String(10), nullable=False)                    # b2b, b2ba, cdnr, cdnra ...
    list: Mapped[str] = mapped_column(String(12), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(3), nullable=False)
    supplier_gstin: Mapped[str] = mapped_column(String(15), nullable=False)
    supplier_name: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    doc_no: Mapped[str] = mapped_column(String(60), nullable=False)
    doc_key: Mapped[str] = mapped_column(String(60), nullable=False)
    doc_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    place_of_supply: Mapped[str] = mapped_column(String(2), default="", server_default="", nullable=False)
    reverse_charge: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    taxable: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    sgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    igst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    cess: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    reason_code: Mapped[str] = mapped_column(String(10), default="", server_default="", nullable=False)
    original_no: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    original_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    supplier_filed_on: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    supplier_period: Mapped[str] = mapped_column(String(7), default="", server_default="", nullable=False)
    portal_action: Mapped[str] = mapped_column(String(10), default="", server_default="", nullable=False)


class ItcMatch(PKMixin, Created, Base):
    """A GSTR-2B line joined to our document, or the decision on a line without one."""

    __tablename__ = "itc_matches"
    __table_args__ = (
        CheckConstraint(_in("decision", (LINKED, NOT_OURS, HOLD)), name="decision_valid"),
        CheckConstraint("result IN ('', 'exact', 'difference', 'probable', 'amended', 'later', 'duplicate')",
                        name="result_valid"),
        CheckConstraint(_in("status", (ACTIVE, UNDONE)), name="status_valid"),
        CheckConstraint("(decision = 'linked') = (itc_document_id IS NOT NULL)", name="linked_to_document"),
        CheckConstraint("(status = 'undone') = (undone_at IS NOT NULL)", name="undone_when_undone"),
        Index("ix_itc_matches_gstr2b_document_id", "gstr2b_document_id"),
        Index("ux_itc_matches_document", "itc_document_id", unique=True, sqlite_where=text("status = 'active'"),
              postgresql_where=text("status = 'active'")),
        Index("ux_itc_matches_undecided", "gstr2b_document_id", unique=True,
              sqlite_where=text("status = 'active' AND decision <> 'linked'"),
              postgresql_where=text("status = 'active' AND decision <> 'linked'")),
    )

    gstr2b_document_id: Mapped[int] = mapped_column(ForeignKey("gstr2b_documents.id"), nullable=False)
    itc_document_id: Mapped[int | None] = mapped_column(ForeignKey("itc_documents.id"), nullable=True)
    decision: Mapped[str] = mapped_column(String(10), nullable=False)
    result: Mapped[str] = mapped_column(String(12), default="", server_default="", nullable=False)
    automatic: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    diff_taxable: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    diff_cgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    diff_sgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    diff_igst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    status: Mapped[str] = mapped_column(String(10), default=ACTIVE, server_default=ACTIVE, nullable=False)
    undone_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    undone_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    undo_reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)


CREDIT, DEBIT = "credit", "debit"
CORRECTED = "corrected"


class GstCreditLedgerEntry(PKMixin, Created, Base):
    """One line of the portal's Electronic Credit Ledger, typed by the Admin (section 5, method B). It shows when claimed
    credit was used. A row with no amount says "nothing until the end of this day". A wrong row is marked corrected and
    entered again."""

    __tablename__ = "gst_credit_ledger_entries"
    __table_args__ = (
        CheckConstraint(_in("kind", (CREDIT, DEBIT)), name="kind_valid"),
        CheckConstraint(_in("status", (ACTIVE, CORRECTED)), name="status_valid"),
        CheckConstraint(_NOT_NEGATIVE, name="amounts_not_negative"),
        CheckConstraint("balance_cgst >= 0 AND balance_sgst >= 0 AND balance_igst >= 0", name="balances_not_negative"),
        CheckConstraint("line_no >= 1", name="line_no_positive"),
        CheckConstraint("return_period IS NULL OR length(return_period) = 7", name="period_length"),
        Index("ux_gst_credit_ledger_entries_line", "entry_date", "line_no", unique=True, sqlite_where=text("status = 'active'"),
              postgresql_where=text("status = 'active'")),
    )

    entry_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)                        # its order within the day
    reference: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    kind: Mapped[str] = mapped_column(String(6), nullable=False)
    return_period: Mapped[str | None] = mapped_column(String(7), nullable=True)          # used or credited by this return
    cgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    sgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    igst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    balance_cgst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    balance_sgst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    balance_igst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default=ACTIVE, server_default=ACTIVE, nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)     # why it was corrected


# ---------------------------------------------------------------------------------------------
# What the database itself refuses. The migration carries its own copy; a test compares the two.
# ---------------------------------------------------------------------------------------------
_ENTRY_FIXED = ("document_id", "kind", "period", "entry_date", "from_state", "to_state", "cause", "cgst", "sgst", "igst",
                "credit_note_id", "reason", "calculation", "interest_proposed", "reverses_id", "created_at", "created_by")
_ENTRY_OPEN = ("status", "report_table", "interest", "filing_id")
_MATCH_FIXED = ("gstr2b_document_id", "itc_document_id", "decision", "result", "automatic", "diff_taxable", "diff_cgst",
                "diff_sgst", "diff_igst", "reason", "created_at", "created_by")
_IMPORT_FIXED = ("period", "version", "sha256", "file_key", "format", "layout", "parts", "generated_on", "document_count",
                 "totals", "created_at", "created_by")

REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("itc_entries", "fixed", changed(*_ENTRY_FIXED) + " OR (OLD.status <> 'planned' AND (" + changed(*_ENTRY_OPEN) + "))",
     "An entry of the credit register cannot be changed: add a new one"),
    ("itc_documents", "source_fixed", changed("purchase_id", "dealer_transaction_id", "supplier_bill_id", "credit_note_id",
                                              "before_erp", "created_at", "created_by"),
     "The source of a credit register row cannot be changed"),
    ("gstr2b_documents", "no_update", None, "A GSTR-2B line cannot be changed"),
    ("gstr2b_imports", "fixed", changed(*_IMPORT_FIXED) + " OR (OLD.status = 'superseded' AND NEW.status <> 'superseded')",
     "An uploaded GSTR-2B cannot be changed: upload the newer file"),
    ("itc_matches", "fixed", changed(*_MATCH_FIXED) + " OR OLD.status = 'undone'",
     "A matching decision cannot be changed: undo it and decide again"),
    ("gst_documents", "bill_fixed", changed("supplier_bill_id"), "An issued tax document cannot be changed"),
)
NO_DELETE = ("itc_entries", "itc_documents", "gstr2b_documents", "gstr2b_imports", "itc_matches", "supplier_bills")
LOOKUPS: tuple[tuple[str, str, str, str, str], ...] = (
    # A movement planned for a month whose GSTR-3B is recorded would never be reported.
    ("itc_entries", "month_open", "INSERT",
     "NEW.status = 'planned' AND EXISTS (SELECT 1 FROM gst_periods p WHERE p.period = NEW.period AND p.status = 'gstr3b_filed')",
     "The GSTR-3B of this month is already filed"),
)
PROTECTED = (SupplierBill, ItcDocument, ItcEntry, Gstr2bImport, Gstr2bDocument, ItcMatch)
protect((*PROTECTED, GstDocument), REFUSED_UPDATES, LOOKUPS, NO_DELETE)

# Batch 2 has a migration of its own, so its rules stay apart.
LEDGER_REFUSED: tuple[tuple[str, str, str | None, str], ...] = (
    ("gst_credit_ledger_entries", "fixed",
     changed("entry_date", "line_no", "reference", "kind", "return_period", "cgst", "sgst", "igst", "balance_cgst", "balance_sgst",
             "balance_igst", "created_at", "created_by") + " OR (OLD.status = 'corrected' AND (" + changed("status", "reason") + "))",
     "A line of the credit ledger cannot be changed: correct it and enter it again"),
)
LEDGER_NO_DELETE = ("gst_credit_ledger_entries",)
protect((GstCreditLedgerEntry,), LEDGER_REFUSED, (), LEDGER_NO_DELETE)


# GstCostEntry.place: where GST that can never be claimed was recognised as a cost
AT_PIECE, AT_LINE, AT_SOLD, AT_GIFT, AT_EXPENSE, AT_METAL, AT_OTHER, AT_LOST = (
    "piece", "line", "sold", "gift", "expense", "metal", "other", "lost")
PLACES = (AT_PIECE, AT_LINE, AT_SOLD, AT_GIFT, AT_EXPENSE, AT_METAL, AT_OTHER, AT_LOST)


class GstCostEntry(PKMixin, Created, Base):
    """GST that can never be claimed, where it became a cost (GST Phase 2, section 7; ``cost.py`` is the only writer). The
    entries of a document add up to its blocked and permanently reversed GST; those at a piece to ``products.gst_cost``."""

    __tablename__ = "gst_cost_entries"
    __table_args__ = (
        CheckConstraint(_in("place", PLACES), name="place_valid"),
        CheckConstraint("(place = 'lost' OR (place IN ('piece', 'sold', 'gift')) = (product_id IS NOT NULL)) AND "
                        "(place = 'lost') = (transfer_event_id IS NOT NULL) AND (place = 'gift') = (gift_id IS NOT NULL) "
                        "AND (place = 'line') = (purchase_item_id IS NOT NULL) AND (place = 'expense') = (expense_id IS NOT NULL)",
                        name="place_given"),
        CheckConstraint("amount <> 0", name="amount_not_zero"),
        Index("ix_gst_cost_entries_document_id", "document_id"),
        Index("ix_gst_cost_entries_product_id", "product_id"),
        Index("ix_gst_cost_entries_entry_date", "entry_date"),
        Index("ix_gst_cost_entries_transfer_event_id", "transfer_event_id"),
    )

    document_id: Mapped[int] = mapped_column(ForeignKey("itc_documents.id"), nullable=False)
    itc_entry_id: Mapped[int | None] = mapped_column(ForeignKey("itc_entries.id"), nullable=True)     # None: only the place changed
    place: Mapped[str] = mapped_column(String(8), nullable=False)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    purchase_item_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_items.id"), nullable=True)
    gift_id: Mapped[int | None] = mapped_column(ForeignKey("scheme_gift_issues.id"), nullable=True)
    expense_id: Mapped[int | None] = mapped_column(ForeignKey("expenses.id"), nullable=True)
    # The loss of goods on their way to another branch (app/modules/transfers).
    transfer_event_id: Mapped[int | None] = mapped_column(ForeignKey("stock_transfer_events.id"), nullable=True)
    entry_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)                      # + a cost, - taken back


COST_REFUSED: tuple[tuple[str, str, str | None, str], ...] = (
    ("gst_cost_entries", "no_update", None, "An entry of GST in cost cannot be changed: add a new one"),
)
COST_NO_DELETE = ("gst_cost_entries",)
protect((GstCostEntry,), COST_REFUSED, (), COST_NO_DELETE)
