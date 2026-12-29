"""Stock Transfer (ERP-DEV-099, database design version 2): goods on their way from one branch to another.

A transfer changes only where goods are, never what they are: every line keeps the piece, the purchase line, the old silver
item or the repair order it is about. It writes nothing to a dealer's or customer's ledger.

* ``StockTransfer`` is a request or a draft until it is dispatched. Then it has its number and its printed challan, and the
  database refuses a change of either.
* ``StockTransferLine`` has what was sent, as it was on that day, and how much of it arrived, came back, was lost or was
  accepted as a difference of the scales. The rest is still on the way; the database refuses less than nothing.
* ``StockTransferEvent`` is one step of one line. Rows are only added.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    JSON,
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
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import PKMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base
from app.modules.gst.document_models import _in
from app.modules.gst.triggers import changed, protect

_MONEY = Numeric(14, 2)
_WT = Numeric(12, 3)
_ZERO = Decimal("0")

# stock_transfers.status
REQUESTED, DRAFT, IN_TRANSIT, COMING_BACK, COMPLETED, CANCELLED = (
    "requested", "draft", "in_transit", "coming_back", "completed", "cancelled")
STATUSES = (REQUESTED, DRAFT, IN_TRANSIT, COMING_BACK, COMPLETED, CANCELLED)
NOT_SENT = (REQUESTED, DRAFT, CANCELLED)
ON_THE_WAY = (IN_TRANSIT, COMING_BACK)

# stock_transfer_lines.kind / .status (draft, in_transit, completed, cancelled)
PIECE, UNTAGGED, METAL, OLD_SILVER, REPAIR = "piece", "untagged", "metal", "old_silver", "repair"
KINDS = (PIECE, UNTAGGED, METAL, OLD_SILVER, REPAIR)
LINE_STATUSES = (DRAFT, IN_TRANSIT, COMPLETED, CANCELLED)

# stock_transfer_events.kind
E_REQUESTED, SENT, RECEIVED, CALLED_BACK, RETURNED, WRITTEN_OFF, WRITE_OFF_REVERSED, DIFFERENCE, SURPLUS, SETTLED, REOPENED, \
    E_CANCELLED = ("requested", "sent", "received", "called_back", "returned", "written_off", "write_off_reversed", "difference",
                   "surplus", "settled_with_customer", "settlement_reopened", "cancelled")
EVENTS = (E_REQUESTED, SENT, RECEIVED, CALLED_BACK, RETURNED, WRITTEN_OFF, WRITE_OFF_REVERSED, DIFFERENCE, SURPLUS, SETTLED,
          REOPENED, E_CANCELLED)

_NOT_SENT = _in("status", NOT_SENT)
_LEFT_PCS = "sent_pcs - received_pcs - returned_pcs - written_off_pcs"
# SQLite keeps decimals as approximate numbers: rounded before they are compared.
_LEFT_WT = "round(sent_wt - received_wt - returned_wt - written_off_wt - difference_wt, 3)"


class StockTransfer(PKMixin, TimestampMixin, Base):
    __tablename__ = "stock_transfers"
    __table_args__ = (
        CheckConstraint("from_branch_id <> to_branch_id", name="branches_differ"),
        CheckConstraint(_in("status", STATUSES), name="status_valid"),
        CheckConstraint(f"({_NOT_SENT}) = (transfer_no IS NULL)", name="number_when_sent"),
        CheckConstraint("(transfer_no IS NULL) = (transfer_date IS NULL) AND (transfer_no IS NULL) = (challan IS NULL) AND "
                        "(challan IS NULL) = (challan_sha256 IS NULL)", name="challan_when_sent"),
        CheckConstraint("status <> 'cancelled' OR trim(cancel_reason) <> ''", name="cancel_reason_given"),
        CheckConstraint("version >= 1", name="version_valid"),
        Index("ix_stock_transfers_from_branch_id_status", "from_branch_id", "status"),
        Index("ix_stock_transfers_to_branch_id_status", "to_branch_id", "status"),
    )

    transfer_no: Mapped[str | None] = mapped_column(String(16), unique=True, nullable=True)
    from_branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    to_branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    transfer_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True, index=True)
    carried_by: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    vehicle_no: Mapped[str] = mapped_column(String(20), default="", server_default="", nullable=False)
    request_note: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    remark: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    challan: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    challan_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)

    lines: Mapped[list["StockTransferLine"]] = relationship(
        back_populates="transfer", lazy="selectin", order_by="StockTransferLine.line_no")

    @property
    def active_lines(self) -> list["StockTransferLine"]:
        return [ln for ln in self.lines if ln.status != CANCELLED]


class StockTransferLine(PKMixin, Base):
    __tablename__ = "stock_transfer_lines"
    __table_args__ = (
        UniqueConstraint("transfer_id", "line_no", name="uq_stock_transfer_lines_transfer_id_line_no"),
        CheckConstraint(_in("kind", KINDS), name="kind_valid"),
        CheckConstraint(_in("status", LINE_STATUSES), name="status_valid"),
        CheckConstraint("(kind = 'piece') = (product_id IS NOT NULL) AND (kind = 'old_silver') = (old_silver_item_id IS NOT NULL) "
                        "AND (kind = 'repair') = (order_id IS NOT NULL) AND (kind <> 'untagged' OR purchase_item_id IS NOT NULL) "
                        "AND (kind IN ('piece', 'untagged') OR purchase_item_id IS NULL)", name="goods_named"),
        CheckConstraint("(kind = 'metal') = (sent_pcs = 0) AND sent_pcs >= 0 AND (kind IN ('untagged', 'metal') OR sent_pcs = 1)",
                        name="pieces_valid"),
        CheckConstraint("sent_wt >= 0 AND (kind <> 'metal' OR sent_wt > 0) AND gross_wt >= 0 AND net_wt >= 0 AND pure_wt >= 0 "
                        "AND challan_value >= 0 AND (cost_as_sent IS NULL OR cost_as_sent >= 0)", name="amounts_valid"),
        CheckConstraint("received_pcs >= 0 AND returned_pcs >= 0 AND written_off_pcs >= 0 AND received_wt >= 0 AND "
                        "returned_wt >= 0 AND written_off_wt >= 0 AND difference_wt >= 0", name="steps_not_negative"),
        CheckConstraint(f"{_LEFT_PCS} >= 0 AND {_LEFT_WT} >= 0", name="never_more_than_sent"),
        CheckConstraint(f"status <> 'completed' OR ({_LEFT_PCS} = 0 AND {_LEFT_WT} = 0)", name="nothing_left_when_completed"),
        CheckConstraint(f"status <> 'in_transit' OR {_LEFT_PCS} > 0 OR {_LEFT_WT} > 0", name="something_left_on_the_way"),
        # The same goods are on one open transfer only.
        *(Index(f"uq_stock_transfer_lines_open_{c}", c, unique=True, sqlite_where=text("status = 'in_transit'"),
                postgresql_where=text("status = 'in_transit'")) for c in ("product_id", "old_silver_item_id", "order_id")),
    )

    transfer_id: Mapped[int] = mapped_column(ForeignKey("stock_transfers.id"), nullable=False)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True, index=True)
    purchase_item_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_items.id"), nullable=True, index=True)
    old_silver_item_id: Mapped[int | None] = mapped_column(ForeignKey("old_silver_items.id"), nullable=True, index=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("product_orders.id"), nullable=True, index=True)
    # As sent.
    tag_number: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    item_name: Mapped[str] = mapped_column(String(200), nullable=False)
    purchase_ref: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    dealer_name: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    sent_pcs: Mapped[int] = mapped_column(Integer, nullable=False)
    sent_wt: Mapped[Decimal] = mapped_column(_WT, nullable=False)            # pure grams of metal, else gross
    gross_wt: Mapped[Decimal] = mapped_column(_WT, default=_ZERO, server_default="0", nullable=False)
    net_wt: Mapped[Decimal] = mapped_column(_WT, default=_ZERO, server_default="0", nullable=False)
    pure_wt: Mapped[Decimal] = mapped_column(_WT, default=_ZERO, server_default="0", nullable=False)
    purity_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 3), nullable=True)
    hsn_code: Mapped[str] = mapped_column(String(8), default="", server_default="", nullable=False)
    cost_as_sent: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)            # None: cost unknown
    challan_value: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    # Where it is now.
    received_pcs: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    received_wt: Mapped[Decimal] = mapped_column(_WT, default=_ZERO, server_default="0", nullable=False)
    returned_pcs: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    returned_wt: Mapped[Decimal] = mapped_column(_WT, default=_ZERO, server_default="0", nullable=False)
    written_off_pcs: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    written_off_wt: Mapped[Decimal] = mapped_column(_WT, default=_ZERO, server_default="0", nullable=False)
    difference_wt: Mapped[Decimal] = mapped_column(_WT, default=_ZERO, server_default="0", nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)

    transfer: Mapped[StockTransfer] = relationship(back_populates="lines")

    @property
    def left_pcs(self) -> int:
        return self.sent_pcs - self.received_pcs - self.returned_pcs - self.written_off_pcs

    @property
    def left_wt(self) -> Decimal:
        return (Decimal(self.sent_wt) - Decimal(self.received_wt) - Decimal(self.returned_wt) - Decimal(self.written_off_wt)
                - Decimal(self.difference_wt)).quantize(Decimal("0.001"))

    def add(self, what: str, pieces: int, grams: Decimal) -> None:
        """Pieces and grams that were ``received``, ``returned``, ``written_off`` (less than 0: found again), or grams of a scale
        ``difference``; the state of the line follows from what is left on the way."""
        if pieces:
            setattr(self, f"{what}_pcs", getattr(self, f"{what}_pcs") + pieces)
        setattr(self, f"{what}_wt", (Decimal(getattr(self, f"{what}_wt")) + grams).quantize(Decimal("0.001")))
        self.status = IN_TRANSIT if self.left_pcs or self.left_wt else COMPLETED


class StockTransferEvent(PKMixin, Base):
    __tablename__ = "stock_transfer_events"
    __table_args__ = (
        UniqueConstraint("transfer_id", "event_no", "part_no", name="uq_stock_transfer_events_transfer_id_event_no_part_no"),
        CheckConstraint(_in("kind", EVENTS), name="kind_valid"),
        CheckConstraint("pieces >= 0 AND weight >= 0 AND (measured_wt IS NULL OR measured_wt >= 0) AND "
                        "(cost_value IS NULL OR cost_value >= 0)", name="amounts_valid"),
        CheckConstraint(f"({_in('kind', (WRITE_OFF_REVERSED, REOPENED))}) = (reverses_id IS NOT NULL)", name="reversal_named"),
        CheckConstraint(f"NOT ({_in('kind', (WRITTEN_OFF, WRITE_OFF_REVERSED, DIFFERENCE, CALLED_BACK, E_CANCELLED, REOPENED))}) "
                        "OR trim(reason) <> ''", name="reason_given"),
        CheckConstraint("expense_id IS NULL OR kind = 'settled_with_customer'", name="expense_of_a_settlement"),
        CheckConstraint("kind <> 'settled_with_customer' OR expense_id IS NOT NULL OR trim(reason) <> ''",
                        name="settlement_explained"),
    )

    transfer_id: Mapped[int] = mapped_column(ForeignKey("stock_transfers.id"), nullable=False)
    event_no: Mapped[int] = mapped_column(Integer, nullable=False)           # one for each save
    part_no: Mapped[int] = mapped_column(Integer, nullable=False)            # one for each line in that save
    line_id: Mapped[int | None] = mapped_column(ForeignKey("stock_transfer_lines.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    event_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    pieces: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    weight: Mapped[Decimal] = mapped_column(_WT, default=_ZERO, server_default="0", nullable=False)
    measured_wt: Mapped[Decimal | None] = mapped_column(_WT, nullable=True)  # what the scale showed
    cost_value: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    cost_discrepancy: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    # Lost untagged goods take their place in the cost order of the purchase line, like an untagged return.
    seq_after_product_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("stock_transfer_events.id"), unique=True, nullable=True)
    expense_id: Mapped[int | None] = mapped_column(ForeignKey("expenses.id"), unique=True, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    request_hash: Mapped[str] = mapped_column(String(64), default="", server_default="", nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


REFUSED_UPDATES = (
    ("stock_transfers", "issued_fixed", f"OLD.transfer_no IS NOT NULL AND ({changed('transfer_no', 'transfer_date', 'from_branch_id', 'to_branch_id', 'challan', 'challan_sha256')})",
     "A dispatched transfer and its challan cannot be changed"),
    ("stock_transfer_lines", "sent_fixed", "OLD.status <> 'draft' AND (" + changed(
        "transfer_id", "line_no", "kind", "product_id", "purchase_item_id", "old_silver_item_id", "order_id", "tag_number", "item_name",
        "purchase_ref", "dealer_name", "sent_pcs", "sent_wt", "gross_wt", "net_wt", "pure_wt", "purity_pct", "hsn_code", "cost_as_sent",
        "challan_value") + ")", "What was dispatched cannot be changed"),
    ("stock_transfer_events", "no_update", None, "A step of a transfer cannot be changed"),
)
NO_DELETE = ("stock_transfers", "stock_transfer_lines", "stock_transfer_events")
protect((StockTransfer, StockTransferLine, StockTransferEvent), REFUSED_UPDATES, (), NO_DELETE)
