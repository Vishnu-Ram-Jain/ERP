"""The GST bill of an expense, of pieces bought for a Product Order and of a Non-Tag Entry (GST Phase 2, section 8).

The screen that owns the entry calls ``save`` or ``cancel`` inside its own save; nothing here commits. The block is
optional: without it every screen works as before. The money, the cost of a piece and the Day Book stay with that screen.
Under reverse charge the supplier is paid without GST, and a supplier without a GSTIN gets the shop's own Self-Invoice.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today, fy_code
from app.common.money import money
from app.core.exceptions import ConflictError, ValidationError
from app.modules.branches import service as branches
from app.modules.gst import documents as docs
from app.modules.gst import options, periods, self_invoice, supply
from app.modules.gst import service as gst
from app.modules.gst.document_models import ISSUED, SI, GstDocument
from app.modules.gst.notes import Line
from app.modules.itc import engine, register, reverse_charge
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.bill_schemas import GstBillIn, GstBillOut
from app.modules.itc.models import (
    ACTIVE,
    CANCELLED,
    CLAIMED,
    EXPENSE,
    NO,
    PART,
    STOCK,
    TEMPORARY,
    YES,
    ItcDocument,
    SupplierBill,
)

ENTITY = "supplier_bill"
_ZERO = Decimal("0")
_ONE = Decimal("1")
_COLUMNS = {EXPENSE: "expense_id", "order": "acquisition_id"}


def _refuse(errors: dict[str, str]) -> None:
    if errors:
        raise ValidationError("GST bill: " + next(iter(errors.values())),
                              details={"field_errors": {f"gst_bill.{k}": v for k, v in errors.items()}})


# ------------------------------------------------------------------ checks
async def _check(session: AsyncSession, b: GstBillIn, day: dt.date, total: Decimal | None, current: SupplierBill | None,
                 case: reverse_charge.Case | None) -> str:
    """Every rule of the block; returns the supply type. ``total``: what the entry says the supplier is paid."""
    e: dict[str, str] = {}
    reg = await gst.registration_on(session, day)
    if not await options.register_active(session, day) or reg is None:
        _refuse({"taxable": "GST can be entered only from the day the GST register starts (Settings → GST → Options)."})
    today = business_today()
    kind = supply.INTRA if (b.state_code or reg.state_code) == reg.state_code else supply.INTER
    if b.reverse_charge_case:
        if case is None:
            _refuse({"reverse_charge_case": "This reverse charge case is switched off for this date (Settings → GST → Options)."})
        if case.key in reverse_charge.ONLY_UNREGISTERED and b.supplier_gstin:
            e["supplier_gstin"] = "A landlord with a GSTIN charges GST on the own invoice: this is not reverse charge."
        if b.tax.total:
            e["cgst"] = "Under reverse charge the supplier charges no GST. The ERP works out what the shop pays."
        if b.supplier_gstin and not (b.invoice_no and b.invoice_date):
            e["invoice_no"] = "Enter the number and date of the supplier's invoice."
        if b.received_on and b.received_on > today:
            e["received_on"] = "The date cannot be in the future."
    else:
        if not b.invoice_no:
            e["invoice_no"] = "Enter the supplier's invoice number."
        if b.invoice_date is None:
            e["invoice_date"] = "Enter the date of the supplier's invoice."
        if not b.tax.total:
            e["cgst"] = "Enter the GST on the bill, or leave the GST bill out."
        if kind == supply.INTRA and b.igst or kind == supply.INTER and (b.cgst or b.sgst):
            e["igst"] = ("The supplier is in our State: enter CGST and SGST." if kind == supply.INTRA
                         else "The supplier is in another State: enter IGST.")
        elif b.cgst != b.sgst:
            e["sgst"] = "CGST and SGST must be the same."
        elif abs(b.tax.total - b.taxable * b.rate / 100) > _ONE:
            e["rate"] = f"{b.rate:f}% of {b.taxable:,.2f} is {money(b.taxable * b.rate / 100):,.2f}, but the GST entered is {b.tax.total:,.2f}."
    if b.invoice_date and b.invoice_date > today:
        e["invoice_date"] = "The invoice date cannot be in the future."
    if b.paid_on and b.paid_on > today:
        e["paid_on"] = "The payment date cannot be in the future."
    bill_total = b.taxable + b.tax.total + b.round_off
    if total is not None and bill_total != total:
        e["taxable"] = f"The bill adds up to {bill_total:,.2f}, but the amount paid is {total:,.2f}."
    if b.claim != YES and len(b.reason) < 5:
        e["reason"] = "Enter why the GST cannot be claimed (at least 5 characters)."
    if b.claim == PART and not b.reverse_charge_case:
        part = Tax(b.claim_cgst, b.claim_sgst, b.claim_igst)
        if not part.within(b.tax) or not 0 < part.total < b.tax.total or part.cgst != part.sgst:
            e["claim_cgst"] = "Enter the part that can be claimed: above 0 and below the GST of the bill, CGST and SGST the same."
    if b.supplier_gstin and b.invoice_no and b.invoice_date:
        if used := await _already_entered(session, b, current):
            e["invoice_no"] = f"The invoice {b.invoice_no} of this supplier is already entered on {used} in this financial year."
    _refuse(e)
    return kind


async def _already_entered(session: AsyncSession, b: GstBillIn, current: SupplierBill | None) -> str:
    """The entry that already holds this invoice, in any screen."""
    D = ItcDocument
    row = (await session.execute(select(D.source_ref).where(
        D.status == ACTIVE, D.doc_type == "INV", D.supplier_gstin == b.supplier_gstin, D.fy == fy_code(b.invoice_date),
        D.doc_key == register.doc_key(b.invoice_no),
        *([] if current is None else [func.coalesce(D.supplier_bill_id, 0) != current.id])).limit(1))).scalar_one_or_none()
    return row or ""


# ------------------------------------------------------------------ save
async def of(session: AsyncSession, kind: str, source_id: int) -> SupplierBill | None:
    return (await session.execute(select(SupplierBill).where(
        getattr(SupplierBill, _COLUMNS[kind]) == source_id, SupplierBill.status == ACTIVE)
        .execution_options(populate_existing=True))).scalar_one_or_none()


async def save(session: AsyncSession, kind: str, source_id: int | None, ref: str, day: dt.date, body: GstBillIn, actor: int, *,
               total: Decimal | None, paid_on: dt.date | None, current: SupplierBill | None = None, reason: str = ""
               ) -> SupplierBill:
    """A new GST bill, or a new version of ``current``. The caller holds the lock of its entry and of the branch."""
    case = await reverse_charge.case_on(session, body.reverse_charge_case, day) if body.reverse_charge_case else None
    kind_of_supply = await _check(session, body, day, total, current, case)
    if case is not None and (current is None or current.reverse_charge_case != case.key) and not await options.register_on(session):
        _refuse({"reverse_charge_case": "The GST register is switched off, so no Self-Invoice can be made (Settings → GST → Options)."})
    tax, rate, code = body.tax, body.rate, body.hsn_code
    if case is not None:
        rate, code = case.rate, case.code
        tax = (Tax(igst=money(body.taxable * rate / 100)) if kind_of_supply == supply.INTER
               else Tax(*[money(body.taxable * rate / 200)] * 2))
    claimable = tax if body.claim == YES else NONE if body.claim == NO else Tax(body.claim_cgst, body.claim_sgst, body.claim_igst)
    if not claimable.within(tax):
        _refuse({"claim_cgst": "The part that can be claimed is more than the GST."})
    today = business_today()
    invoice_date = body.invoice_date or day
    b = current or SupplierBill(kind=kind, created_by=actor, version=0, **({_COLUMNS[kind]: source_id} if kind in _COLUMNS else {}))
    before = gst.values(b) if current is not None else None
    if current is not None:
        await _open_for_change(session, current, "change")
    paid = body.paid_on if kind == STOCK else paid_on
    own = await _self_invoice_of(session, b) if current is not None else None
    supplied, rule = None, ""
    if case is not None:
        supplied, rule = reverse_charge.services(
            paid_on=paid, invoice_date=body.invoice_date, supplier_registered=bool(body.supplier_gstin),
            self_invoice=own.document_date if own is not None else today, recorded=today)
    for k, v in {
        "supplier_name": body.supplier_name, "supplier_gstin": body.supplier_gstin, "state_code": body.state_code,
        "invoice_no": body.invoice_no or ref, "invoice_date": invoice_date, "fy": fy_code(invoice_date), "hsn_code": code,
        "taxable": body.taxable, "rate": rate, **tax.heads(), "round_off": body.round_off,
        "total": body.taxable + body.round_off + (tax.total if case is None else _ZERO), "claim": body.claim,
        "claim_cgst": claimable.cgst, "claim_sgst": claimable.sgst, "claim_igst": claimable.igst, "reason": body.reason,
        "reverse_charge_case": body.reverse_charge_case, "received_on": body.received_on if case is not None else None,
        "time_of_supply": supplied, "time_rule": rule, "paid_on": paid, "updated_by": actor,
    }.items():
        setattr(b, k, v)
    b.version += 1
    session.add(b)
    await session.flush()
    issue = case is not None and not body.supplier_gstin
    if issue or own is not None:
        await periods.lock(session, periods.month_of(today))         # the lock order: month, credit document, number series
    await register.sync_bill(session, b, ref, day, actor, reason=reason)
    if issue or own is not None:
        await self_invoice.follow(session, own, await _draft(session, b, ref, day, kind_of_supply, own) if issue else None,
                                  "supplier_bill_id", b.id, actor, reason=reason)
    await record_audit(session, actor_user_id=actor, action="create" if before is None else "update", entity_type=ENTITY,
                       entity_id=b.id, before=before, after=gst.values(b))
    return b


async def cancel(session: AsyncSession, b: SupplierBill, ref: str, day: dt.date, actor: int, reason: str) -> None:
    """The entry was cancelled, or its GST bill taken off."""
    await _open_for_change(session, b, "cancel")
    before = gst.values(b)
    b.status, b.version, b.updated_by = CANCELLED, b.version + 1, actor
    await session.flush()
    own = await _self_invoice_of(session, b)
    if own is not None:
        await periods.lock(session, own.reporting_period)
    await register.sync_bill(session, b, ref, day, actor, reason=reason)
    await self_invoice.follow(session, own, None, "supplier_bill_id", b.id, actor, reason=reason)
    await record_audit(session, actor_user_id=actor, action="cancel", entity_type=ENTITY, entity_id=b.id, before=before,
                       after=gst.values(b))


def as_entered(b: SupplierBill) -> GstBillIn:
    """The saved bill as the form would send it, when only the date of the entry changes."""
    fields = {f: getattr(b, f) for f in GstBillIn.model_fields if f != "paid_on"}
    if b.reverse_charge_case:
        fields |= dict.fromkeys(("rate", "cgst", "sgst", "igst"), _ZERO)
        if not b.supplier_gstin:
            fields |= {"invoice_no": "", "invoice_date": None}
    return GstBillIn(**fields)


async def changed(session: AsyncSession, current: SupplierBill | None, body: GstBillIn | None) -> bool:
    """Whether a save of the entry would change its GST bill."""
    if current is None or body is None:
        return (current is None) != (body is None)
    fields = ["supplier_name", "supplier_gstin", "state_code", "taxable", "round_off", "claim", "reason", "reverse_charge_case"]
    if not body.reverse_charge_case:
        fields += ["invoice_no", "invoice_date", "hsn_code", "rate", "cgst", "sgst", "igst"]
    if body.claim == PART:
        fields += ["claim_cgst", "claim_sgst", "claim_igst"]
    if current.kind == STOCK:
        fields.append("paid_on")
    if any(getattr(current, f) != getattr(body, f) for f in fields):
        return True
    return bool(body.reverse_charge_case) and (body.received_on != current.received_on or bool(body.invoice_no) and (
        body.invoice_no, body.invoice_date) != (current.invoice_no, current.invoice_date))


async def locked_because(session: AsyncSession, b: SupplierBill) -> str:
    """Why the GST of a bill can no longer change, or ""."""
    doc = await register.of(session, "supplier_bill_id", b.id)
    if doc is not None:
        bal = engine.balance((await engine.entries_of(session, [doc.id]))[doc.id])
        if bal.posted[CLAIMED].plus(bal.now[TEMPORARY]).total:
            return ("Its GST is already claimed in a recorded return. Correct the credit first in GST → Registers → Input credit.")
    own = await _self_invoice_of(session, b)
    if own is not None and periods.ended(own.reporting_period):
        return f"Its Self-Invoice {own.doc_no} belongs to a month that has ended."
    return ""


async def _open_for_change(session: AsyncSession, b: SupplierBill, what: str) -> None:
    if why := await locked_because(session, b):
        raise ConflictError(f"The GST bill cannot be {'cancelled' if what == 'cancel' else 'changed'}. {why} Nothing was saved.",
                            details={"field_errors": {"gst_bill.taxable": why}})


# ------------------------------------------------------------------ the Self-Invoice
async def _self_invoice_of(session: AsyncSession, b: SupplierBill) -> GstDocument | None:
    return (await session.execute(select(GstDocument).where(
        GstDocument.supplier_bill_id == b.id, GstDocument.doc_type == SI, GstDocument.status == ISSUED))).scalar_one_or_none()


async def _draft(session: AsyncSession, b: SupplierBill, ref: str, day: dt.date, kind: str, own: GstDocument | None) -> docs.Draft:
    today = business_today()
    reg = await gst.registration_on(session, today)
    party = docs.PartyDetails("supplier", b.id, b.supplier_name, state_code=b.state_code or reg.state_code)
    line = Line(key=0, description=reverse_charge.NAMES[b.reverse_charge_case], hsn=b.hsn_code, unit="NA", pcs=0, quantity=_ZERO,
                taxable=b.taxable, cgst=b.cgst, sgst=b.sgst, igst=b.igst, gross=None, net=None, purity=None)
    return docs.Draft(doc_type=SI, day=own.document_date if own is not None else today, transaction_date=day, party=party,
                      branch_id=await branches.current_id(session), lines=[line], line_items=[None], tax_rate=b.rate, supply=kind, place=reg.state_code, rule=supply.SERVICE, reverse_charge=True,
                      supplier_bill_id=b.id, source_ref=ref,
                      extra={"supplier_invoice_no": "", "supplier_invoice_date": ""})


# ------------------------------------------------------------------ reading
async def out(session: AsyncSession, b: SupplierBill | None) -> GstBillOut | None:
    if b is None:
        return None
    o = GstBillOut.model_validate(b)
    doc = await register.of(session, "supplier_bill_id", b.id)
    if doc is not None:
        o.itc_document_id = doc.id
        bal = engine.balance((await engine.entries_of(session, [doc.id]))[doc.id])
        o.states = {k: v.out() for k, v in bal.now.items() if v.total}
    o.locked = await locked_because(session, b)
    own = await _self_invoice_of(session, b)
    if own is not None:
        o.self_invoice_no, o.self_invoice_id = own.doc_no, own.id
    return o
