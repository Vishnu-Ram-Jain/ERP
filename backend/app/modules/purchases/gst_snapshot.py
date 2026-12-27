"""The GST a purchase keeps for itself (GST Phase 1A).

At posting the purchase copies the dealer's GSTIN, State and registration type, the three rates and the three parts of the
tax. From then on nothing is re-read from the Tax Master or the dealer: an amendment calculates with the saved rates unless the
user picks another tax row, and takes the dealer's current details only when asked (or when the dealer itself changes).

``tax_source``: ``saved`` (calculated at posting), ``amended`` (the tax changed later; the first figures are in the change
history and the audit log), ``imported`` (as the old system gave it), ``derived`` (reserved) and "" (no split available). A
purchase without a saved rate is never given one by inference: an amendment asks for the tax.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common import gstin as gstin_rules
from app.common.dates import business_today
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.dealers.models import UNREGISTERED, Dealer
from app.modules.gst.models import REPORTABLE, ImportRecord
from app.modules.gst.schemas import MissingRow
from app.modules.purchases import pricing
from app.modules.purchases.models import STATUS_POSTED, Purchase, PurchaseItem
from app.modules.taxes.models import Tax

SAVED, AMENDED, IMPORTED = "saved", "amended", "imported"
PARTS = ("cgst", "sgst", "igst")
SUPPLIER = ("supplier_gstin", "supplier_state_code", "supplier_reg_type")
# Written to the change history when an amendment moves them.
LOGGED = (*(f"{p}_rate" for p in PARTS), *PARTS, "tax_source", *SUPPLIER)
_ZERO = Decimal("0")


def selection(p: Purchase) -> tuple:
    return p.tax_type or "", p.tax_detail_id, p.tax_detail_sgst_id


def has_rates(p: Purchase) -> bool:
    return bool(p.tax_source) and all(getattr(p, f"{x}_rate") is not None for x in PARTS)


def saved_rates(p: Purchase) -> dict[int, Decimal]:
    """The purchase's own rates by Tax Master row, for the calculation."""
    if p.tax_type == pricing.TAX_TYPE_CGST_SGST:
        return {p.tax_detail_id: Decimal(p.cgst_rate), p.tax_detail_sgst_id: Decimal(p.sgst_rate)}
    return {p.tax_detail_id: Decimal(p.igst_rate)}


def needs_choice(p: Purchase) -> bool:
    """The purchase has tax, but no saved rate to calculate an amendment with."""
    has_tax = money(p.tax_amount) != 0 or pricing.tax_is_complete(p) or any(
        i.tax_id or money(i.tax_val) != 0 for i in p.active_items)
    return has_tax and not (has_rates(p) and (money(p.tax_amount) == 0 or pricing.tax_is_complete(p)))


def kept_rates(p: Purchase, before: tuple, needed: bool, chosen: bool) -> bool:
    """After the amendment's values were applied: whether the saved rates still apply. Refuses to go on when the purchase
    has none and the user did not choose the tax."""
    if needed and not chosen:
        raise ValidationError(
            "This purchase was saved before its GST rate was kept with it. Choose the tax again (Tax Type and Tax Details), as on "
            "the supplier's invoice, and save. The rate is never worked out by the ERP.",
            details={"field_errors": {"tax_detail_id": "choose the tax"}})
    return not needed and has_rates(p) and selection(p) == before


def _store(p: Purchase, rates: dict[int, Decimal], source: str) -> None:
    ids = pricing.tax_row_ids(p) if pricing.tax_is_complete(p) else []
    names = ("cgst", "sgst") if p.tax_type == pricing.TAX_TYPE_CGST_SGST else ("igst",)
    found = {n: rates[i] for n, i in zip(names, ids)}
    for n in PARTS:
        rate = found.get(n, _ZERO)
        setattr(p, f"{n}_rate", rate)
        setattr(p, n, money(Decimal(p.tax_base or 0) * rate / Decimal("100")))
    if sum((getattr(p, n) for n in PARTS), _ZERO) != money(p.tax_amount):
        raise ValidationError("The GST of this purchase changed since it was saved. Open it, save it again and then post it.")
    p.tax_source = source


def _supplier(dealer: Dealer | None) -> dict[str, str]:
    if dealer is None:
        return dict.fromkeys(SUPPLIER, "")
    # An old dealer's free text is not a GSTIN: only a well-formed one is copied.
    gstin = gstin_rules.normalise(dealer.gstin_number)
    return dict(zip(SUPPLIER, (gstin if gstin_rules.GSTIN_RE.match(gstin) else "", dealer.state_code or "", dealer.gst_reg_type or "")))


def freeze(p: Purchase, dealer: Dealer | None, rates: dict[int, Decimal]) -> dict:
    """At posting. Returns the original figures for the audit log."""
    _store(p, rates, SAVED)
    for f, v in _supplier(dealer).items():
        setattr(p, f, v)
    return {"supplier_invoice_date": str(p.supplier_invoice_date or ""), "tax_base": str(p.tax_base), "tax_basis": p.tax_basis,
            "tax_amount": str(p.tax_amount), **{f: str(getattr(p, f)) for f in LOGGED}}


def amended(p: Purchase, before: dict, rates: dict[int, Decimal], *, kept: bool, needed: bool, dealer: Dealer | None,
            refresh: bool) -> None:
    """After an amendment was recalculated. A purchase whose split is not available stays so, unless its tax was chosen now."""
    if refresh:
        for f, v in _supplier(dealer).items():
            setattr(p, f, v)
    if not p.is_settlement or (not p.tax_source and not needed and not pricing.tax_selected(p)):
        return
    source = p.tax_source
    if source == IMPORTED and kept and money(p.tax_amount) == money(before["tax_amount"]):
        return                                                  # an imported split stays exactly as it was given
    _store(p, rates, source or AMENDED)
    if any(getattr(p, f) != before[f] for f in (*(f"{x}_rate" for x in PARTS), *PARTS)):
        p.tax_source = AMENDED


async def row_date_problems(session: AsyncSession, p: Purchase) -> list[str]:
    """A tax row that is switched off, or does not apply on the supplier's invoice date, cannot be chosen."""
    day: dt.date = p.supplier_invoice_date or p.transaction_date or business_today()
    out = []
    for f in ("tax_detail_id", "tax_detail_sgst_id"):
        row = await session.get(Tax, getattr(p, f)) if getattr(p, f) else None
        if row is None:
            continue
        if not row.is_active:
            out.append(f"'{row.label}' is switched off in the Tax Master; choose another tax")
        elif row.valid_from and day < row.valid_from:
            out.append(f"'{row.label}' applies only from {row.valid_from:%d-%m-%Y}, and the invoice is of {day:%d-%m-%Y}")
        elif row.valid_to and day > row.valid_to:
            out.append(f"'{row.label}' applies only until {row.valid_to:%d-%m-%Y}, and the invoice is of {day:%d-%m-%Y}")
    return out


def warning(p: Purchase, dealer: Dealer | None) -> str:
    """The approved warning (owner decision 29): the purchase is saved, its input credit stays pending."""
    if money(p.tax_amount) == 0:
        return ""
    if p.status == STATUS_POSTED and p.tax_source:
        reg_type, missing = p.supplier_reg_type, [n for f, n in (
            ("supplier_reg_type", "GST registration type"), ("supplier_state_code", "State")) if not getattr(p, f)]
        if p.supplier_reg_type != UNREGISTERED and not p.supplier_gstin:
            missing.append("GSTIN")
    elif dealer is not None:
        reg_type, missing = dealer.gst_reg_type, dealer.gst_missing
    else:
        return ""
    if missing:
        return f"Credit pending: the dealer's {', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not recorded."
    if reg_type == UNREGISTERED:
        return "Credit pending: the dealer is recorded as unregistered, but this purchase has GST."
    return ""


async def incomplete(session: AsyncSession) -> list[MissingRow]:
    """Posted purchases whose GST details are not complete: from the register's first day on, and earlier ones that still count
    (in the input credit register, or imported to be reported here). Listed only, never corrected."""
    from app.modules.gst import registers                                                  # no import cycle
    to_report = select(ImportRecord.id).where(ImportRecord.entity_type == "purchase", ImportRecord.entity_id == Purchase.id,
                                              ImportRecord.gst_status == REPORTABLE).exists()
    rows = (await session.execute(select(Purchase).where(
        or_(await registers.counted(session), to_report), Purchase.is_deleted.is_(False), Purchase.status == STATUS_POSTED, or_(Purchase.tax_amount != 0, Purchase.tax_source == IMPORTED))
        .order_by(Purchase.id.desc()))).unique().scalars().all()
    no_code = set((await session.execute(select(PurchaseItem.purchase_id).where(
        PurchaseItem.is_deleted.is_(False), PurchaseItem.hsn_id.is_(None)).distinct())).scalars())
    imported = set((await session.execute(select(ImportRecord.entity_id).where(ImportRecord.entity_type == "purchase"))).scalars())
    out = []
    for p in rows:
        why = []
        if not has_rates(p) or any(getattr(p, x) is None for x in PARTS):
            why.append("GST split not available")
        elif sum((getattr(p, x) for x in PARTS), _ZERO) != money(p.tax_amount):
            why.append("GST parts do not add up to the total")
        if p.tax_source or p.id in imported:
            why += [name for f, name in (("supplier_reg_type", "Supplier registration type"), ("supplier_state_code", "Supplier State"),
                                         ("supplier_invoice_date", "Supplier invoice date")) if not getattr(p, f)]
            if p.supplier_reg_type != UNREGISTERED and not p.supplier_gstin:
                why.append("Supplier GSTIN")
        if p.id in no_code:
            why.append("HSN code on a line")
        if why:
            out.append(MissingRow(id=p.id, name=f"{p.receipt_no or p.id} · {p.invoice_no}", missing=why))
    return out
