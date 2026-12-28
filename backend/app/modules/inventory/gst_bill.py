"""The supplier's GST bill of a Non-Tag Entry (GST Phase 2, section 8). It never changes the piece's Purchase Value.

One bill may cover several pieces entered one after another. The screen records no payment, so the date the supplier was
paid is typed on the bill. Pieces from a purchase or an order have their GST on that purchase or order.
"""
import datetime as dt

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today, business_tz
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, ValidationError
from app.modules.branches import service as branches
from app.modules.inventory import service
from app.modules.inventory.models import Product
from app.modules.itc import bills, cost, register
from app.modules.itc.models import ACTIVE, STOCK, SupplierBill


class StockBillIn(BaseModel):
    """The bill as it should be; ``same_as``: the Tag Number of a piece on the same bill; both empty: no bill."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    gst_bill: bills.GstBillIn | None = None
    same_as: str = Field(default="", max_length=30)
    reason: str = Field(min_length=5, max_length=255)

    @model_validator(mode="after")
    def _one(self):
        if self.gst_bill is not None and self.same_as:
            raise ValueError("Enter the bill, or name a piece on the same bill, not both")
        return self


async def of(session: AsyncSession, product: Product) -> SupplierBill | None:
    if product.supplier_bill_id is None:
        return None
    b = await session.get(SupplierBill, product.supplier_bill_id, populate_existing=True)
    return b if b is not None and b.status == ACTIVE else None


async def entered_on(session: AsyncSession, product: Product) -> dt.date:
    """The Inward Date; without one (it is optional), the day the piece was entered."""
    if product.inward_date is not None:
        return product.inward_date
    created = (await session.execute(select(Product.created_at).where(Product.id == product.id))).scalar_one_or_none()
    return created.astimezone(business_tz()).date() if created is not None else business_today()


async def attach(session: AsyncSession, product: Product, body: bills.GstBillIn, actor: int, *, current: SupplierBill | None = None,
                 reason: str = "") -> None:
    if body.reverse_charge_case:
        raise ValidationError("Reverse charge is entered on an expense, not on goods.",
                              details={"field_errors": {"gst_bill.reverse_charge_case": "not for goods"}})
    ref = product.tag_number
    if current is not None:
        ref = (await _tags(session, current.id) or [ref])[0]
    b = await bills.save(session, STOCK, None, ref, await entered_on(session, product), body, actor, total=None, paid_on=None, current=current,
                         reason=reason)
    product.supplier_bill_id = b.id
    await _share_again(session, b.id, actor)


async def _share_again(session: AsyncSession, bill_id: int, actor: int) -> None:
    """The pieces on the bill changed: its GST that can never be claimed is shared by those on it now."""
    await session.flush()
    await cost.regroup(session, await register.of(session, "supplier_bill_id", bill_id), actor)


async def _tags(session: AsyncSession, bill_id: int) -> list[str]:
    """The pieces on a bill, in the order they were entered; a voided piece does not count."""
    return list((await session.execute(select(Product.tag_number).where(
        Product.supplier_bill_id == bill_id, Product.is_deleted.is_(False)).order_by(Product.id))).scalars())


async def release(session: AsyncSession, product: Product, actor: int, reason: str) -> None:
    """The piece leaves its bill. The bill is cancelled with its last piece."""
    b = await of(session, product)
    if b is None:
        return
    left = [t for t in await _tags(session, b.id) if t != product.tag_number]
    if not left:
        await bills.cancel(session, b, product.tag_number, await entered_on(session, product), actor, reason)
    product.supplier_bill_id = None if left else b.id
    if left:
        await _share_again(session, b.id, actor)


async def save(session: AsyncSession, product_id: int, body: StockBillIn, actor: int) -> Product:
    await lock_row(session, Product, product_id)
    product = await service.get_product(session, product_id)
    await session.refresh(product)
    if product.purchase_item_id is not None or product.order_item_id is not None or product.old_silver_line_id is not None:
        raise ConflictError("The GST of this piece is on its purchase or order. A bill is entered only for a Non-Tag Entry.")
    now = await of(session, product)
    if body.same_as:
        other = (await session.execute(select(Product).where(Product.tag_number == body.same_as.upper(), Product.is_deleted.is_(False))
                                       )).unique().scalar_one_or_none()
        other = await branches.known(session, other)
        shared = await of(session, other) if other is not None else None
        if shared is None or other.id == product.id:
            raise ValidationError(f"{body.same_as} has no GST bill.", details={"field_errors": {"same_as": "has no GST bill"}})
        if now is None or now.id != shared.id:
            await release(session, product, actor, body.reason)
            product.supplier_bill_id = shared.id
            await _share_again(session, shared.id, actor)
    elif body.gst_bill is None:
        if now is None:
            raise ValidationError("Nothing was changed.")
        await release(session, product, actor, body.reason)
        product.supplier_bill_id = None
    else:
        if now is not None and not await bills.changed(session, now, body.gst_bill):
            raise ValidationError("Nothing was changed.")
        await attach(session, product, body.gst_bill, actor, current=now, reason=body.reason)
    product.updated_by = actor
    await session.commit()
    return product
