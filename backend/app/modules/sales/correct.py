"""Correct a bill's tax details: tax type, buyer's GSTIN or name, or the code of an item (GST Phase 1B, owner decision 27).

Admin only (``gst:correct``), with a reason. The customer's bill total, payments, ledger, stock and prices do not change:
only which tax is charged and to whom. In the month of the invoice it makes a new revision; later, a full Credit Note and
a new invoice. Another customer is not a correction: that is cancel and rebill.
"""
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common import gstin as gstin_rules
from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import raise_field_errors
from app.core.exceptions import ConflictError, ValidationError
from app.modules.customers.models import Customer
from app.modules.dealers.models import Dealer
from app.modules.gst import corrections
from app.modules.gst import sale_documents as tax_docs
from app.modules.gst import service as gst
from app.modules.sales import service
from app.modules.sales.edit import _replay
from app.modules.sales.models import CANCELLED, CUSTOMER, EV_EDIT, Sale, SaleEvent
from app.modules.sales.schemas import CorrectionPreview, InvoiceCorrection, InvoiceCorrectionDraft
from app.rbac.models import User

_ZERO = Decimal("0")
_HUNDRED = Decimal("100")
_KEPT = ("party_name", "supply", "b2b", "buyer_gstin", "cgst", "sgst", "igst", "delivery_mode", "delivery_address",
         "delivery_state_code", "supply_rule", "supply_reason")


def snapshot(sale: Sale) -> dict:
    return {**{k: None if getattr(sale, k) is None else str(getattr(sale, k)) for k in _KEPT},
            "hsn": {i.tag_number: i.hsn_code for i in sale.items if i.is_active}}


async def _apply(session: AsyncSession, sale: Sale, body: InvoiceCorrectionDraft) -> tuple[dict, dict]:
    """Change the bill's tax details in this transaction. Returns them before and after."""
    errors: dict[str, str] = {}
    before = snapshot(sale)
    today = business_today()
    party = await service.load_party(session, sale.party_type, sale.customer_id, sale.dealer_id)
    gstin = body.buyer_gstin
    if gstin and gstin != sale.buyer_gstin and (why := gstin_rules.problem(gstin)):
        errors["buyer_gstin"] = f"Buyer {why}."
    repair = sale.repair_charge is not None
    rates, taxes = await service.sale_taxes(session, body.supply, sale.bill_date, repair=repair)
    if rates.cgst + rates.sgst + rates.igst != sale.cgst_rate + sale.sgst_rate + sale.igst_rate:
        raise ConflictError("The Tax Master now has another GST rate for this bill's date, so its tax type cannot be "
                            "corrected. Check Settings → GST → Tax rates.")
    place = await tax_docs.check_supply(
        session, today, supply_type=body.supply, party=party, gstin=gstin, repair=repair, delivery_mode=body.delivery_mode,
        delivery_address=body.delivery_address, delivery_state=body.delivery_state_code, reason=body.supply_reason,
        errors=errors)
    items = {i.id: i for i in sale.items if i.is_active}
    for n, x in enumerate(body.hsn):
        r = await gst.rate_on(session, x.hsn_code, sale.bill_date) or await gst.rate_on(session, x.hsn_code, today)
        if x.sale_item_id not in items:
            errors[f"hsn.{n}"] = "This item is not on the bill."
        elif r is None:
            errors[f"hsn.{n}"] = f"{x.hsn_code} is not in Settings → GST → Codes and rates."
        elif Decimal(r.rate) != rates.cgst + rates.sgst + rates.igst:
            errors[f"hsn.{n}"] = f"{x.hsn_code} has {r.rate.normalize():f}% GST, not the rate of this bill."
    raise_field_errors(errors, "Cannot correct this invoice: ")
    for x in body.hsn:
        items[x.sale_item_id].hsn_code = x.hsn_code
    sale.party_name = body.buyer_name or sale.party_name
    sale.supply, sale.b2b, sale.buyer_gstin, sale.taxes = body.supply, bool(gstin), gstin, taxes
    sale.cgst_rate, sale.sgst_rate, sale.igst_rate = rates.cgst, rates.sgst, rates.igst
    if (sale.supply == "inter") != (before["supply"] == "inter"):
        for t in ("cgst", "sgst", "igst"):
            setattr(sale, t, money(sale.taxable_value * getattr(rates, t) / _HUNDRED))
    if place is not None:
        sale.buyer_state_code, sale.delivery_mode = place.buyer_state, place.delivery_mode
        sale.delivery_address, sale.delivery_state_code = place.delivery_address, place.delivery_state
        sale.supply_rule, sale.supply_reason = place.rule, place.reason
    after = snapshot(sale)
    if after == before:
        raise ValidationError("No changes to save.")
    await session.flush()
    return before, after


async def _check(session: AsyncSession, sale: Sale) -> None:
    if sale.status == CANCELLED:
        raise ConflictError(f"Bill {sale.bill_no} is cancelled; it cannot be corrected.")
    if not await tax_docs.active(session):
        raise ConflictError("Correct invoice works once the GST register has started (Settings → GST).")
    await tax_docs.import_guard(session, sale.id)


async def preview(session: AsyncSession, sale_id: int, body: InvoiceCorrectionDraft) -> CorrectionPreview:
    """What saving would issue. The change is made and taken back again; nothing is saved."""
    sale = await service.load(session, sale_id)
    await _check(session, sale)
    issued = await tax_docs.before(session, sale)
    try:
        await _apply(session, sale, body)
        documents, warnings = await tax_docs.preview(session, sale, await tax_docs.bill_of(session, sale), issued=issued,
                                                     correct=True)
        return CorrectionPreview(documents=documents, warnings=warnings, taxable_value=sale.taxable_value, cgst=sale.cgst,
                                 sgst=sale.sgst, igst=sale.igst, bill_total=sale.bill_total)
    finally:
        await session.rollback()


async def correct(session: AsyncSession, sale_id: int, body: InvoiceCorrection, actor: User, *,
                  idempotency_key: str | None) -> tuple[int, bool]:
    key = service.check_key(idempotency_key)
    req_hash = service.request_hash(body)
    if (done := await _replay(session, key, req_hash, actor.id)) is not None:
        return done, True
    sale = await service.load(session, sale_id)
    await lock_row(session, Sale, sale.id)
    await gst.lock_branch(session, sale.branch_id)
    await lock_row(session, Customer if sale.party_type == CUSTOMER else Dealer, sale.customer_id or sale.dealer_id,
                   "updated_at")
    if (done := await _replay(session, key, req_hash, actor.id)) is not None:
        await session.rollback()
        await session.refresh(actor)
        return done, True
    sale = await service.load(session, sale_id)
    await _check(session, sale)
    issued = await tax_docs.before(session, sale)
    before, after = await _apply(session, sale, body)
    event_no = max((e.event_no for e in await service.events_of(session, sale.id)), default=0) + 1
    event = SaleEvent(sale_id=sale.id, event_no=event_no, kind=EV_EDIT, event_date=business_today(), idempotency_key=key,
                      request_hash=req_hash, reason=body.reason, created_by=actor.id,
                      details={"correction": True, "previous": before, "new": after, "removed": [], "added": []})
    session.add(event)
    sale.updated_by = actor.id
    await session.flush()
    await record_audit(session, actor_user_id=actor.id, action="correct_invoice", entity_type=service.ENTITY,
                       entity_id=sale.id, before=before, after={**after, "bill_no": sale.bill_no, "reason": body.reason})
    made = await tax_docs.on_changed(session, issued, sale, event, actor.id, reason=body.reason, correct=True)
    if before["supply"] != after["supply"]:
        await corrections.tax_type(session, sale, made, body.reason, actor.id)
    await session.commit()
    return sale.id, False
