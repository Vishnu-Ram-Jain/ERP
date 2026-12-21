"""What Sales calls in the coupon module, and nothing else (docs/COUPON_MODULE.md section 5). It imports no service, so
Sales can import it. A coupon is stored on a bill as line discounts, so a bill of any other discount mode is left alone
without a query."""
import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.modules.coupons.models import Coupon, CouponLot, CouponLotTerms, CouponRedemption
from app.modules.sales.models import D_LINE, Sale, SaleEvent


async def on_bill(session: AsyncSession, sale: Sale) -> CouponRedemption | None:
    """The coupon in use on this bill."""
    if sale.discount_mode != D_LINE:
        return None
    return (await session.execute(select(CouponRedemption).where(
        CouponRedemption.sale_id == sale.id, CouponRedemption.reversed_at.is_(None)))).scalar_one_or_none()


async def release(session: AsyncSession, sale: Sale, event: SaleEvent, reason: str, actor: int) -> None:
    """The whole bill is cancelled: its coupon's use is reversed in the same save. The caller holds the bill's lock and
    commits. The use stays on record; whether the coupon works again depends only on its dates."""
    use = await on_bill(session, sale)
    if use is None:
        return
    use.reversed_at, use.reversed_by = dt.datetime.now(dt.timezone.utc), actor
    use.reversal_reason, use.reversal_event_id = reason, event.id
    serial, lot_no, until = (await session.execute(
        select(Coupon.serial, CouponLot.lot_no, CouponLotTerms.valid_until)
        .join(CouponLot, CouponLot.id == Coupon.lot_id).join(CouponLotTerms, CouponLotTerms.id == Coupon.terms_id)
        .where(Coupon.id == use.coupon_id))).one()
    await record_audit(session, actor_user_id=actor, action="coupon.use_reversed", entity_type="coupon",
                       entity_id=use.coupon_id, after={
                           "lot_no": lot_no, "serial": serial, "bill_no": sale.bill_no, "sale_id": sale.id,
                           "amount": str(use.amount), "reason": reason, "in_date": until >= business_today()})
