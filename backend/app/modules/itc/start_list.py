"""Purchases made in the ERP before the GST register started (GST Phase 2, section 12). The register makes nothing up for
them. The Admin may add one that still matters: its credit was claimed earlier, so that the 180-day rule and later credit
notes are followed, or it was not claimed yet. Opening balances of the old ERP have no invoices and cannot be added."""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.dealers import ledger
from app.modules.gst import options
from app.modules.gst.service import values
from app.modules.itc import register
from app.modules.itc.amounts import Tax
from app.modules.itc.models import ACTIVE, ItcDocument
from app.modules.purchases.models import STATUS_POSTED, Purchase


class EarlierPurchase(BaseModel):
    purchase_id: int
    ref: str
    entry_date: dt.date
    dealer_name: str
    invoice_no: str
    invoice_date: dt.date | None
    tax: Decimal
    on_credit: bool


async def candidates(session: AsyncSession) -> list[EarlierPurchase]:
    """GST purchases of the year before the start that are not in the register."""
    start = await options.register_start(session)
    if start is None:
        return []
    have = select(ItcDocument.id).where(ItcDocument.purchase_id == Purchase.id, ItcDocument.status == ACTIVE).exists()
    rows = (await session.execute(select(Purchase).options(selectinload(Purchase.dealer)).where(
        Purchase.status == STATUS_POSTED, Purchase.is_deleted.is_(False), Purchase.reverse_charge.is_(False), Purchase.tax_source != "",
        Purchase.transaction_date < start, Purchase.transaction_date >= start - dt.timedelta(days=365), ~have)
        .order_by(Purchase.transaction_date.desc(), Purchase.id.desc()))).unique().scalars()
    return [EarlierPurchase(purchase_id=p.id, ref=p.receipt_no, entry_date=p.transaction_date, dealer_name=p.dealer.name if p.dealer else "",
                            invoice_no=p.invoice_no or "", invoice_date=p.supplier_invoice_date, tax=(p.cgst or 0) + (p.sgst or 0) + (p.igst or 0),
                            on_credit=any(ledger.outstanding_for(p))) for p in rows if (p.cgst or 0) + (p.sgst or 0) + (p.igst or 0)]


async def add(session: AsyncSession, purchase_id: int, *, claimed: Tax, claimed_on: dt.date | None, reason: str, actor: int) -> int:
    """``claimed``: how much was already claimed outside the ERP, with the day that return was filed."""
    await lock_row(session, Purchase, purchase_id, "updated_at")
    p = (await session.execute(select(Purchase).where(Purchase.id == purchase_id, Purchase.is_deleted.is_(False))
                               .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    start = await options.register_start(session)
    if p is None or p.status != STATUS_POSTED:
        raise NotFoundError("Purchase not found")
    if start is None or p.transaction_date >= start:
        raise ConflictError("Only a purchase from before the start of the GST register is added here.")
    if await register.of(session, "purchase_id", p.id) is not None:
        raise ConflictError(f"{p.receipt_no} is already in the register.")
    tax = Tax(p.cgst or 0, p.sgst or 0, p.igst or 0) if p.tax_source else Tax()
    if p.reverse_charge or not tax.total or p.supplier_invoice_date is None:
        raise ConflictError(f"{p.receipt_no} has no GST charged by the dealer, or no invoice date. Amend the purchase first.")
    if not claimed.within(tax):
        raise ValidationError(f"The GST of {p.receipt_no} is {tax.total:,.2f}.", details={"field_errors": {"claimed": "more than the GST"}})
    if claimed.total and (claimed_on is None or not p.transaction_date <= claimed_on <= business_today()):
        raise ValidationError("Enter the day the return with this claim was filed.", details={"field_errors": {"claimed_on": "required"}})
    doc = await register.sync_purchase(session, p, actor, reason=reason, before=(claimed, claimed_on))
    await record_audit(session, actor_user_id=actor, action="add_before_erp", entity_type=register.ENTITY, entity_id=doc.id,
                       after={**values(doc), "claimed": claimed.text(), "claimed_on": str(claimed_on or ""), "reason": reason})
    await session.commit()
    return doc.id
