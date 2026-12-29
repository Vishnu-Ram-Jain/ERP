"""Dealer Purchase — a metal/goods purchase (receipt) from a dealer.

A ``Purchase`` is one purchase invoice/receipt (header) with many
``PurchaseItem`` lines (the Received Metal Details grid). Computed money/weight
figures are recomputed from the lines + header inputs on every save; the exact
formulas live in ``service`` (best-effort silver-trade defaults, documented
there). The auto-generated, immutable ``receipt_no`` is the primary reference for
the purchase across inventory, transactions, returns and reports.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text, false, func, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.types import UTCDateTime
from app.common.models import AuditMixin, OfBranchMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base
from app.modules.dealers.models import Dealer
from app.modules.hsn_codes.models import HsnCode
from app.modules.product_categories.models import ProductCategory
from app.modules.product_sections.models import ProductSection
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.product_types.models import ProductType
from app.modules.taxes.models import Tax

_WT = Numeric(12, 3)
_MONEY = Numeric(14, 2)
_PCT = Numeric(8, 3)
_TAX_RATE = Numeric(6, 3)

STATUS_DRAFT = "draft"
STATUS_POSTED = "posted"
# Posted then cancelled: kept (with its Receipt No) for history; tagged pieces reversed.
STATUS_CANCELLED = "cancelled"


class Purchase(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "purchases"
    __table_args__ = (
        Index("ix_purchases_branch_id_transaction_date", "branch_id", "transaction_date"),
        CheckConstraint("tax_source IN ('', 'saved', 'amended', 'imported', 'derived')", name="tax_source_valid"),
    )

    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    # Generated when the purchase is POSTED (drafts have none); immutable after.
    receipt_no: Mapped[str | None] = mapped_column(
        String(40), unique=True, nullable=True, index=True
    )
    # The Receipt No issued before the current format (``receipts``), kept by the renumbering
    # migration f6d2b8e4a7c1: old -> new mapping, still searchable. NULL for receipts issued
    # in the current format.
    original_receipt_no: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    # Lifecycle: draft -> posted. A posted purchase is locked for regular users;
    # only holders of ``purchase:amend`` may change it, through a controlled,
    # field-audited amendment (see ``amendment``).
    status: Mapped[str] = mapped_column(
        String(12), default=STATUS_DRAFT, server_default=STATUS_DRAFT, nullable=False, index=True
    )
    posted_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    posted_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    invoice_no: Mapped[str] = mapped_column(String(60), default="", index=True)

    dealer_id: Mapped[int | None] = mapped_column(ForeignKey("dealers.id"), nullable=True)
    product_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_types.id"), nullable=True
    )
    received_type: Mapped[str] = mapped_column(String(30), default="Direct Purchase")

    txn_type: Mapped[str] = mapped_column(String(10), default="Metal")  # Value / Metal
    txn_adjust_type: Mapped[str] = mapped_column(String(40), default="")
    business_model: Mapped[str] = mapped_column(String(20), default="Credit")  # Cash and Carry / Credit
    cr_days: Mapped[int] = mapped_column(Integer, default=0)
    credit_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    transaction_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True, index=True)

    # Bill value / charges
    bill_value_by: Mapped[str] = mapped_column(String(30), default="Net Weight & Value")
    hallmark_charge: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    hm_tax_pct: Mapped[Decimal] = mapped_column(_PCT, default=Decimal("0"))
    hm_tax_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    hm_tax_with_charge: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    current_rate: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    bill_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))

    # Tax / payment
    tax_detail_id: Mapped[int | None] = mapped_column(ForeignKey("taxes.id"), nullable=True)
    tax_amount: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    total_with_tax: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    round_off: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    tcs_collected: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    payment_mode: Mapped[str] = mapped_column(String(30), default="")
    remark: Mapped[str] = mapped_column(Text, default="")
    image_path: Mapped[str] = mapped_column(String(255), default="")

    # TDS
    tds_applicable_amt: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    tds_slab_pct: Mapped[Decimal] = mapped_column(_PCT, default=Decimal("0"))
    tds_amount: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    pay_amount: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))

    # Summary aggregates (recomputed from lines)
    total_pcs: Mapped[int] = mapped_column(Integer, default=0)
    gross_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))
    net_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))
    pure_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))
    mc_amt: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    tot_piece_rate: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    stone_cost: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    misc_cost: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))

    # Dealer CR/DR snapshot for this transaction
    curr_txn_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    curr_txn_metal: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))

    # ---- Settlement rules (owner decisions 2026-12-04; see ``pricing``) ----
    # 2 = saved under the settlement rules. NULL = historical: keeps its original
    # calculation (Bill Value / Charges section, line tax) and is never in the ledger.
    calc_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Purchase-level tax: basis ("Whole Purchase" / "Other Charges Only") and type
    # ("IGST" -> tax_detail_id is an IGST row; "CGST + SGST" -> tax_detail_id is the
    # CGST row and tax_detail_sgst_id the SGST row).
    tax_basis: Mapped[str] = mapped_column(String(30), default="", server_default="")
    tax_type: Mapped[str] = mapped_column(String(20), default="", server_default="")
    tax_detail_sgst_id: Mapped[int | None] = mapped_column(ForeignKey("taxes.id"), nullable=True)
    # Summary figures (each a separate concept; formulas in service._compute_settlement).
    metal_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"), server_default="0")
    other_charges: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"), server_default="0")
    gross_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"), server_default="0")
    tax_base: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"), server_default="0")
    charges_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"), server_default="0")
    settle_pure_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"), server_default="0")
    total_cost_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"), server_default="0")

    # ---- GST snapshot (GST Phase 1A): frozen at posting, never re-read from a master ----
    supplier_invoice_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    # GST Phase 1B. "Silver settlement as two sales" as it was at posting (empty = before the GST register): the GST
    # basis is then the whole purchase. Reverse charge: the shop itself pays the GST.
    metal_two_supply: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    reverse_charge: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    supplier_gstin: Mapped[str] = mapped_column(String(15), default="", server_default="", nullable=False)
    supplier_state_code: Mapped[str] = mapped_column(String(2), default="", server_default="", nullable=False)
    supplier_reg_type: Mapped[str] = mapped_column(String(20), default="", server_default="", nullable=False)
    # NULL = not available (a purchase saved before the snapshot, or an import that did not give it).
    cgst_rate: Mapped[Decimal | None] = mapped_column(_TAX_RATE, nullable=True)
    sgst_rate: Mapped[Decimal | None] = mapped_column(_TAX_RATE, nullable=True)
    igst_rate: Mapped[Decimal | None] = mapped_column(_TAX_RATE, nullable=True)
    cgst: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    sgst: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    igst: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    # Where the figures above come from (``gst_snapshot``); "" = no split available.
    tax_source: Mapped[str] = mapped_column(String(12), default="", server_default="", nullable=False)

    # Relationships
    dealer: Mapped[Dealer | None] = relationship(foreign_keys=[dealer_id], lazy="joined")
    product_type: Mapped[ProductType | None] = relationship(
        foreign_keys=[product_type_id], lazy="joined"
    )
    tax_detail: Mapped[Tax | None] = relationship(foreign_keys=[tax_detail_id], lazy="joined")
    tax_detail_sgst: Mapped[Tax | None] = relationship(foreign_keys=[tax_detail_sgst_id], lazy="joined")
    # No delete-orphan: purchase lines are never hard-deleted (their ids are
    # referenced by tagged inventory). Removal is a soft delete.
    items: Mapped[list["PurchaseItem"]] = relationship(
        back_populates="purchase",
        cascade="save-update, merge",
        order_by="PurchaseItem.line_no",
    )

    # Split payments of a Cash and Carry purchase (one row per mode). Never hard-deleted:
    # a removed payment is soft-deleted, like a removed line.
    payments: Mapped[list["PurchasePayment"]] = relationship(
        back_populates="purchase",
        cascade="save-update, merge",
        order_by="PurchasePayment.line_no",
        lazy="selectin",
    )

    @property
    def active_items(self) -> list["PurchaseItem"]:
        return [i for i in self.items if not i.is_deleted]

    @property
    def active_payments(self) -> list["PurchasePayment"]:
        return [p for p in self.payments if not p.is_deleted]

    @property
    def is_posted(self) -> bool:
        return self.status == STATUS_POSTED

    @property
    def is_settlement(self) -> bool:
        """Saved under the settlement rules (not a historical purchase)."""
        return self.calc_version == 2

    @property
    def metal_rate(self) -> Decimal | None:
        """The Metal Rate the Purchase List shows (ERP-DEV-010). Settlement rules: the one
        Rate/Grm shared by every weight line (posting refuses differing rates); None when the
        purchase has no weight line with a rate, or a draft's lines still differ. Historical
        purchases: their stored Current Rate, as before (None when 0)."""
        if not self.is_settlement:
            return self.current_rate if self.current_rate else None
        rates = {Decimal(i.rate_per_gram) for i in self.active_items
                 if i.transaction_type != "piece" and Decimal(i.rate_per_gram or 0) > 0}
        return rates.pop() if len(rates) == 1 else None


class PurchaseItem(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "purchase_items"

    purchase_id: Mapped[int] = mapped_column(
        ForeignKey("purchases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    line_no: Mapped[int] = mapped_column(Integer, default=1)

    hsn_id: Mapped[int | None] = mapped_column(ForeignKey("hsn_codes.id"), nullable=True)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_categories.id"), nullable=True
    )
    subcategory_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_subcategories.id"), nullable=True
    )
    section_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_sections.id"), nullable=True
    )

    # Pricing method of this line: "piece" or "gm" (see ``pricing``). NULL only on
    # legacy lines saved before Transaction Type existed (combined calculation).
    transaction_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    pcs: Mapped[int] = mapped_column(Integer, default=0)
    gross_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))
    net_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))
    purity: Mapped[Decimal] = mapped_column(_PCT, default=Decimal("0"))
    # Owner 2026-12-12: the purity the dealer billed, kept when the purity of a line with
    # tagged pieces is corrected in an amendment. NULL = the same as ``purity``. When set,
    # the purchase is calculated from it (Pure Wt, settlement, dealer balance never move
    # because of a correction); ``purity`` drives the pieces in stock and future tagging.
    billed_purity: Mapped[Decimal | None] = mapped_column(_PCT, nullable=True)
    misc_cost: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    stone_cost: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))

    calc_type: Mapped[str] = mapped_column(String(20), default="Touch in %")  # Wastage / Touch in % / Both
    wastage: Mapped[Decimal] = mapped_column(_PCT, default=Decimal("0"))
    wst_type: Mapped[str] = mapped_column(String(10), default="%")  # /gm, flat, %, /pcs
    tot_wst: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))
    touch_pct: Mapped[Decimal] = mapped_column(_PCT, default=Decimal("0"))
    pure_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))

    mc_value: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    mc_units: Mapped[str] = mapped_column(String(10), default="flat")  # flat / gm
    mc_per_gram: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    mc_amt: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))

    piece_rate: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    piece_rate_units: Mapped[str] = mapped_column(String(10), default="flat")  # flat (= per Piece) / gm (legacy)
    tot_piece_rate: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    rate_per_gram: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    # Other charges converted to weight at this line's Rate/Grm (Pure Wt With Charges
    # As Wt only; 0 otherwise).
    charges_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"), server_default="0")

    sub_total: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    tax_id: Mapped[int | None] = mapped_column(ForeignKey("taxes.id"), nullable=True)
    tax_val: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    total_with_tax: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    remark: Mapped[str] = mapped_column(Text, default="")

    purchase: Mapped[Purchase] = relationship(back_populates="items")
    hsn: Mapped[HsnCode | None] = relationship(foreign_keys=[hsn_id], lazy="joined")
    category: Mapped[ProductCategory | None] = relationship(
        foreign_keys=[category_id], lazy="joined"
    )
    subcategory: Mapped[ProductSubcategory | None] = relationship(
        foreign_keys=[subcategory_id], lazy="joined"
    )
    section: Mapped[ProductSection | None] = relationship(
        foreign_keys=[section_id], lazy="joined"
    )
    tax: Mapped[Tax | None] = relationship(foreign_keys=[tax_id], lazy="joined")


class PurchasePayment(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, OfBranchMixin, Base):
    """One payment of a Cash and Carry purchase (split payments, 2026-12-08).

    A purchase has at most one active row per mode (partial unique index); the rows
    must add up to its Net Payable to be posted or amended (``lifecycle.payment_problems``).
    Rows are reconciled by mode, updated in place and soft-deleted, never recreated.
    """

    __tablename__ = "purchase_payments"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="amount_not_negative"),
        Index(
            "ux_purchase_payments_active_mode", "purchase_id", "mode", unique=True,
            sqlite_where=text("is_deleted = 0"), postgresql_where=text("is_deleted = false"),
        ),
    )

    purchase_id: Mapped[int] = mapped_column(
        ForeignKey("purchases.id"), nullable=False, index=True
    )
    # Display order (1, 2, ...): assigned on insert, never renumbered.
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    # Cash / Bank Transfer / UPI / Cheque (checked by the application: pricing.PAYMENT_MODES).
    mode: Mapped[str] = mapped_column(String(30), nullable=False)
    amount: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"), nullable=False)
    # Optional: UPI transaction id, cheque number, bank reference.
    reference: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)

    purchase: Mapped[Purchase] = relationship(back_populates="payments")


class PurchaseChangeLog(PKMixin, Base):
    """Field-level history of changes to a posted (locked) purchase.

    Append-only. One amendment (a single save) shares an ``amendment_no``.
    """

    __tablename__ = "purchase_change_logs"

    purchase_id: Mapped[int] = mapped_column(
        ForeignKey("purchases.id"), nullable=False, index=True
    )
    receipt_no: Mapped[str] = mapped_column(String(40), default="")
    amendment_no: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    purchase_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("purchase_items.id"), nullable=True, index=True
    )
    line_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # update | add_line | remove_line | recompute | post | delete | image | cancel | reverse
    change_type: Mapped[str] = mapped_column(String(20), default="update", nullable=False)
    field: Mapped[str] = mapped_column(String(60), default="")
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    changed_by: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    changed_at: Mapped[dt.datetime] = mapped_column(
        UTCDateTime(), server_default=func.now(), nullable=False, index=True
    )
