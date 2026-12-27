"""Pydantic schemas for the Dealer Purchase module."""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.common.money import Money
from app.modules.dealer_transactions.schemas import MetalIn
from app.modules.purchases.pricing import CASH_AND_CARRY

TaxBasis = Literal["", "Whole Purchase", "Other Charges Only"]
TaxType = Literal["", "IGST", "CGST + SGST"]

# A reason a user must give (amendment, cancellation): 5-500 characters AFTER trimming
# surrounding whitespace, so blank or padded-short text is rejected and the reason that
# is stored is the trimmed text.
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]


# The code of the silver given to the dealer (7106 or 7112); not sent = the saved one, else the one in Settings.
SilverHsn = Annotated[str, StringConstraints(strip_whitespace=True, max_length=8)] | None


class LabelRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str


class NameRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class DealerRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    short_code: str
    contact_number: str


# ---------- Line items ----------
class PurchaseItemBase(BaseModel):
    # Existing line id: updates that line IN PLACE. Omit for a new line.
    id: int | None = None
    hsn_id: int | None = None
    category_id: int | None = None
    subcategory_id: int | None = None
    section_id: int | None = None
    # Pricing method of this line: "piece" or "gm". Omitted: a NEW line is "gm"; an
    # existing line keeps its stored method (legacy lines stay legacy until chosen).
    transaction_type: Literal["piece", "gm"] | None = None
    pcs: int = Field(default=0, ge=0)
    gross_wt: Decimal = Field(default=Decimal("0"), ge=0)
    net_wt: Decimal = Field(default=Decimal("0"), ge=0)
    purity: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    # Money inputs are normalised to the nearest paisa (ROUND_HALF_UP) on receipt.
    misc_cost: Money = Field(default=Decimal("0"), ge=0)
    stone_cost: Money = Field(default=Decimal("0"), ge=0)
    calc_type: str = "Touch in %"
    wastage: Decimal = Field(default=Decimal("0"), ge=0)
    wst_type: str = "%"
    touch_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    mc_value: Money = Field(default=Decimal("0"), ge=0)
    mc_units: str = "flat"
    piece_rate: Money = Field(default=Decimal("0"), ge=0)
    piece_rate_units: str = "flat"
    rate_per_gram: Money = Field(default=Decimal("0"), ge=0)
    tax_id: int | None = None
    remark: str = ""


class PurchaseItemRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    line_no: int
    hsn: LabelRef | None = None
    category: NameRef | None = None
    subcategory: NameRef | None = None
    section: NameRef | None = None
    # "piece" | "gm"; null = legacy line (combined calculation, pre-dates the field).
    transaction_type: str | None = None
    pcs: int
    gross_wt: Decimal
    net_wt: Decimal
    purity: Decimal
    # Owner 2026-12-12: the purity the dealer billed, when a tagged line's purity was
    # corrected (the purchase is calculated from it); null = same as Purity.
    billed_purity: Decimal | None = None
    misc_cost: Decimal
    stone_cost: Decimal
    calc_type: str
    wastage: Decimal
    wst_type: str
    tot_wst: Decimal
    touch_pct: Decimal
    pure_wt: Decimal
    mc_value: Decimal
    mc_units: str
    mc_per_gram: Decimal
    mc_amt: Decimal
    piece_rate: Decimal
    piece_rate_units: str
    tot_piece_rate: Decimal
    rate_per_gram: Decimal
    charges_wt: Decimal = Decimal("0")
    sub_total: Decimal
    tax: LabelRef | None = None
    tax_val: Decimal
    total_with_tax: Decimal
    remark: str
    # Tagging status of this line (inventory already created from it).
    tagged_qty: int = 0
    tagged_g_wt: Decimal = Decimal("0")
    pending_qty: int = 0
    # Fields that can no longer change because pieces are tagged from this line.
    locked_fields: list[str] = Field(default_factory=list)

    # HSN uses hsn_name; expose it as {id, label}
    @staticmethod
    def hsn_label(hsn) -> "LabelRef | None":
        return LabelRef(id=hsn.id, label=hsn.hsn_name) if hsn else None


# ---------- Payments (Cash and Carry) ----------
class PaymentIn(BaseModel):
    """One payment of a Cash and Carry purchase, identified by its mode."""
    mode: Annotated[str, StringConstraints(strip_whitespace=True)]
    # Rounded to the paisa (ROUND_HALF_UP). > 0 is a posting rule: a draft may hold 0.
    amount: Money = Field(default=Decimal("0"), ge=0)
    reference: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    line_no: int
    mode: str
    amount: Decimal
    reference: str = ""


# ---------- Header ----------
class PurchaseBase(BaseModel):
    # Leading/trailing spaces are never part of a dealer invoice number (PUR-029).
    invoice_no: Annotated[str, StringConstraints(strip_whitespace=True)] = ""
    # The date on the supplier's invoice (GST Phase 1A); the Transaction Date is the shop's own.
    supplier_invoice_date: dt.date | None = None
    dealer_id: int | None = None
    product_type_id: int | None = None
    received_type: str = "Direct Purchase"
    txn_type: str = "Metal"
    txn_adjust_type: str = ""
    business_model: str = "Credit"
    cr_days: int = 0
    credit_date: dt.date | None = None
    transaction_date: dt.date | None = None
    bill_value_by: str = "Net Weight & Value"
    # Money inputs are normalised to the nearest paisa (ROUND_HALF_UP) on receipt.
    hallmark_charge: Money = Field(default=Decimal("0"), ge=0)
    hm_tax_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    current_rate: Money = Field(default=Decimal("0"), ge=0)
    # Purchase-level tax (the only tax of a purchase under the settlement rules):
    # basis, type and the Tax master row(s) — tax_detail_id is the IGST row, or the
    # CGST row with tax_detail_sgst_id the SGST row.
    tax_basis: TaxBasis = ""
    tax_type: TaxType = ""
    tax_detail_id: int | None = None
    tax_detail_sgst_id: int | None = None
    # The shop pays the GST itself (GST Phase 1B): no tax of the dealer, a Self-Invoice instead. Off by its setting.
    reverse_charge: bool = False
    round_off: Money = Decimal("0")
    tcs_collected: Money = Decimal("0")
    # Credit: the single Payment Mode. Cash and Carry: ignored, derived from ``payments``.
    payment_mode: str = ""
    # Cash and Carry split payments. None (not sent) keeps the stored payments; [] removes them.
    payments: list[PaymentIn] | None = None
    remark: str = ""
    tds_applicable_amt: Money = Field(default=Decimal("0"), ge=0)
    tds_slab_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    items: list[PurchaseItemBase] = Field(default_factory=list)

    @model_validator(mode="after")
    def _cash_and_carry_has_no_credit(self):
        """Cash and Carry has no credit period (owner rule): whatever credit values were
        sent (e.g. left over from Credit), the purchase is stored with Cr.Days 0 and the
        Credit Date equal to the Transaction Date — as every existing Cash and Carry
        purchase already is. Applies to every save: create, draft edit and amendment."""
        if self.business_model == CASH_AND_CARRY:
            self.cr_days = 0
            self.credit_date = self.transaction_date
        return self


class PurchaseCreate(PurchaseBase):
    pass


class PurchaseUpdate(PurchaseBase):
    pass


class PurchaseAmend(PurchaseBase):
    """Controlled amendment of a POSTED purchase. A reason is mandatory."""

    reason: Reason
    # The user chose the tax now: needed when the purchase has tax but no saved rate (GST Phase 1A).
    tax_selected: bool = False
    # Take the dealer's present GSTIN, State and registration type into the purchase.
    refresh_supplier: bool = False
    # Cash and Carry: the silver given to the dealer. None (not sent) keeps it; [] takes it off.
    silver: list[MetalIn] | None = Field(default=None, max_length=20)
    silver_hsn: SilverHsn = None


class PurchasePost(BaseModel):
    """Posting. ``silver``: what was given to the dealer on a Cash and Carry purchase (see ``purchases.silver``)."""
    silver: list[MetalIn] = Field(default=[], max_length=20)
    silver_hsn: SilverHsn = None


class SilverPreviewIn(BaseModel):
    """``purchase_id``: the posted purchase being amended."""
    purchase_id: int | None = None
    dealer_id: int
    transaction_date: dt.date
    silver: list[MetalIn] = Field(max_length=20)
    silver_hsn: SilverHsn = None
    refresh_supplier: bool = False


class SilverRow(BaseModel):
    gross_wt: Decimal
    purity_pct: Decimal
    pure_wt: Decimal


class SilverFigures(BaseModel):
    hsn_code: str
    rate_per_gram: Decimal
    tax_rate: Decimal
    supply: str
    pure_wt: Decimal
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    total: Decimal                              # the Metal Invoice, GST included


class SilverPreview(BaseModel):
    figures: SilverFigures | None = None
    txn_date: dt.date | None = None
    documents: list[dict] = []
    warnings: list[str] = []


class SilverOut(SilverFigures):
    """The silver given on a Cash and Carry purchase. ``dealer_owes``: what it was worth beyond the dealer's invoice."""
    transaction_id: int
    txn_no: str
    txn_date: dt.date
    status: str
    rows: list[SilverRow]
    invoice_no: str
    dealer_owes: Decimal


class PurchaseCancel(BaseModel):
    reason: Reason


class ChangeLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    amendment_no: int
    change_type: str
    purchase_item_id: int | None = None
    line_no: int | None = None
    field: str
    old_value: str
    new_value: str
    reason: str
    changed_by: int | None = None
    changed_by_name: str = ""
    changed_at: dt.datetime


class TaxLine(BaseModel):
    """One purchase-level tax component (IGST, or CGST and SGST)."""
    label: str
    tax_type: str
    rate: Decimal
    amount: Decimal


class DealerCrDr(BaseModel):
    """Dealer CR/DR Details. Signed figures: + Credit (the shop owes the dealer),
    - Debit (the dealer owes the shop). See ``dealers.ledger``."""
    # Imported opening position, as stored on the dealer master (one side of each pair is 0).
    credit_value: Decimal = Decimal("0")
    debit_value: Decimal = Decimal("0")
    credit_metal: Decimal = Decimal("0")
    debit_metal: Decimal = Decimal("0")
    opening_value: Decimal = Decimal("0")
    opening_metal: Decimal = Decimal("0")
    # Opening + ledger, without this purchase's own entries.
    previous_value: Decimal = Decimal("0")
    previous_metal: Decimal = Decimal("0")
    # This purchase's settlement (Net Payable value / Settlement Pure Wt).
    curr_txn_value: Decimal = Decimal("0")
    curr_txn_metal: Decimal = Decimal("0")
    # What it adds to the outstanding balance (0 for Cash and Carry / historical).
    added_value: Decimal = Decimal("0")
    added_metal: Decimal = Decimal("0")
    bal_value: Decimal = Decimal("0")
    bal_metal: Decimal = Decimal("0")
    # False for a historical purchase (saved before the dealer ledger existed).
    in_ledger: bool = True


class PurchaseListRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    receipt_no: str | None = None
    # The number issued before the current Receipt No format (renumbered 2026-12-09), if any.
    original_receipt_no: str | None = None
    status: str = "draft"
    posted_at: dt.datetime | None = None
    invoice_no: str
    transaction_date: dt.date | None
    dealer: DealerRef | None = None
    product_type: LabelRef | None = None
    received_type: str
    category_display: str = ""
    subcategory_display: str = ""
    floor_display: str = ""
    section_display: str = ""
    gross_wt: Decimal
    net_wt: Decimal
    tot_piece_rate: Decimal
    pure_wt: Decimal
    bill_value: Decimal
    tax_amount: Decimal
    total_with_tax: Decimal
    current_rate: Decimal
    # The Metal Rate shown in the Purchase List (ERP-DEV-010): the Rate/Grm shared by every
    # weight line, or a historical purchase's Current Rate; null when there is none.
    metal_rate: Decimal | None = None
    # 2 = settlement rules; null = historical (original calculation).
    calc_version: int | None = None
    total_cost_value: Decimal = Decimal("0")
    settle_pure_wt: Decimal = Decimal("0")
    pay_amount: Decimal = Decimal("0")
    # Credit: the Payment Mode chosen. Cash and Carry: the payments' summary (one mode,
    # "Split", or "") — or, on a purchase recorded before split payments, its single mode.
    payment_mode: str = ""
    updated_at: dt.datetime


class PurchaseDetail(PurchaseListRow):
    branch_id: int
    dealer_id: int | None = None
    product_type_id: int | None = None
    txn_type: str
    txn_adjust_type: str
    business_model: str
    cr_days: int
    credit_date: dt.date | None = None
    bill_value_by: str
    hallmark_charge: Decimal
    hm_tax_pct: Decimal
    hm_tax_value: Decimal
    hm_tax_with_charge: Decimal
    tax_detail_id: int | None = None
    tax_detail: LabelRef | None = None
    tax_basis: str = ""
    tax_type: str = ""
    tax_detail_sgst_id: int | None = None
    tax_detail_sgst: LabelRef | None = None
    tax_lines: list[TaxLine] = Field(default_factory=list)
    # GST Phase 1A: what the purchase keeps for itself (rates and parts: null = split not available).
    supplier_invoice_date: dt.date | None = None
    supplier_gstin: str = ""
    supplier_state_code: str = ""
    supplier_reg_type: str = ""
    cgst_rate: Decimal | None = None
    sgst_rate: Decimal | None = None
    igst_rate: Decimal | None = None
    cgst: Decimal | None = None
    sgst: Decimal | None = None
    igst: Decimal | None = None
    tax_source: str = ""
    gst_warning: str = ""                 # "Credit pending: ..." (never blocks a save)
    tax_choice_needed: bool = False       # an amendment must choose the tax: no rate was kept
    import_blocked: str = ""              # why an imported purchase cannot be amended or cancelled
    reverse_charge: bool = False
    metal_two_supply: bool | None = None  # "silver settlement as two sales" as it was at posting
    metal_value: Decimal = Decimal("0")
    other_charges: Decimal = Decimal("0")
    gross_value: Decimal = Decimal("0")
    tax_base: Decimal = Decimal("0")
    charges_wt: Decimal = Decimal("0")
    round_off: Decimal
    tcs_collected: Decimal
    remark: str
    image_path: str
    tds_applicable_amt: Decimal
    tds_slab_pct: Decimal
    tds_amount: Decimal
    total_pcs: int
    mc_amt: Decimal
    stone_cost: Decimal
    misc_cost: Decimal
    posted_by_name: str = ""
    cancelled_at: dt.datetime | None = None
    cancelled_by_name: str = ""
    cancel_reason: str = ""
    amendment_count: int = 0
    tagged_qty: int = 0
    items: list[PurchaseItemRow] = Field(default_factory=list)
    cr_dr: DealerCrDr = Field(default_factory=DealerCrDr)
    # While silver settlement counts as two sales: the dealer's invoice with GST, and the silver given on the purchase.
    # Net Payable is the first less the second.
    invoice_total: Decimal = Decimal("0")
    silver: SilverOut | None = None
    # Split payments (Cash and Carry). payment_balance = Net Payable - payments_total
    # (positive: still to pay; negative: overpaid). payment_status: not_applicable (Credit),
    # not_required (Net Payable 0, no rows), incomplete, overpaid, complete.
    payments: list[PaymentOut] = Field(default_factory=list)
    payments_total: Decimal = Decimal("0")
    payment_balance: Decimal = Decimal("0")
    payment_status: str = "not_applicable"
    # A Cash and Carry purchase recorded before split payments: its single Payment Mode
    # (display only; no payment row exists for it). None otherwise.
    recorded_payment_mode: str | None = None


class PurchaseSummary(BaseModel):
    count: int
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    bill_value: Decimal
    total_with_tax: Decimal
    total_cost_value: Decimal = Decimal("0")


class PagedPurchases(BaseModel):
    items: list[PurchaseListRow]
    total: int
    page: int
    page_size: int
    summary: PurchaseSummary


class PhotoOut(BaseModel):
    path: str
