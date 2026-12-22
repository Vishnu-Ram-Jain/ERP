"""Cancelling and editing coupon lots (docs/COUPON_MODULE.md section 4). A printed coupon never changes: its paper
and the ERP must agree. Nothing is deleted; every change is audited."""
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.core.exceptions import ConflictError, ValidationError
from app.modules.coupons import printing
from app.modules.coupons.lots import COUPON, LOT, check_terms, coupon_row, locked_lot, now, snapshot, used_on
from app.modules.coupons.models import PRINTED, UNPRINTED, Coupon, CouponLotTerms, CouponPrintItem
from app.modules.coupons.schemas import TermsUpdate


async def _touch_unprinted(session: AsyncSession, lot_id: int, expected: int, **values) -> None:
    """Changes every unprinted coupon of the lot; refused when their number is not the one the user was shown."""
    done = await session.execute(update(Coupon).where(
        Coupon.lot_id == lot_id, Coupon.print_state == UNPRINTED, Coupon.cancelled_at.is_(None))
        .values(**values).execution_options(synchronize_session=False))
    if done.rowcount != expected:
        raise ConflictError(f"This lot now has {done.rowcount} unprinted coupons, not {expected}: someone else changed "
                            "it. Reload the page. Nothing was saved.")


async def cancel_remaining(session: AsyncSession, lot_id: int, expected: int, reason: str, actor: int) -> None:
    try:
        lot = await locked_lot(session, lot_id)
        await printing.close_unopened(session, lot, actor)
        at = now()
        await _touch_unprinted(session, lot.id, expected, cancelled_at=at, cancelled_by=actor, cancel_reason=reason,
                               updated_by=actor, updated_at=at)
        await record_audit(session, actor_user_id=actor, action="coupon_lot.cancel_remaining", entity_type=LOT,
                           entity_id=lot.id, after={"lot_no": lot.lot_no, "cancelled": expected, "reason": reason})
        await session.commit()
    except Exception:
        await session.rollback()
        raise


async def cancel_printed(session: AsyncSession, coupon_id: int, reason: str, actor: int) -> int:
    """Cancels one printed coupon; its paper may be with a customer. Returns its lot."""
    try:
        lot = await locked_lot(session, (await coupon_row(session, coupon_id)).lot_id)
        c = await coupon_row(session, coupon_id)
        if c.cancelled_at is not None:
            raise ConflictError("This coupon is already cancelled.")
        if c.print_state != PRINTED:
            raise ConflictError("This coupon has not been printed. Cancel the remaining coupons of the lot instead.")
        if (await session.execute(select(CouponPrintItem.id).where(
                CouponPrintItem.coupon_id == c.id, CouponPrintItem.result.is_(None)))).first():
            raise ConflictError("This coupon is in a reprint nobody has answered yet. Say what came out first.")
        bill_no = (await used_on(session, [c.id])).get(c.id)
        if bill_no:
            raise ConflictError(f"This coupon was used on bill {bill_no}, so it cannot be cancelled.")
        c.cancelled_at = c.updated_at = now()
        c.cancelled_by = c.updated_by = actor
        c.cancel_reason = reason
        await session.flush()
        await record_audit(session, actor_user_id=actor, action="coupon.cancel", entity_type=COUPON, entity_id=c.id,
                           after={"lot_no": lot.lot_no, "serial": c.serial, "reason": reason})
        lot_id = lot.id
        await session.commit()
        return lot_id
    except Exception:
        await session.rollback()
        raise


async def edit_terms(session: AsyncSession, lot_id: int, body: TermsUpdate, actor: int) -> None:
    """A new terms version, for the unprinted coupons only."""
    try:
        lot = await locked_lot(session, lot_id)
        last = (await session.execute(select(CouponLotTerms).where(CouponLotTerms.lot_id == lot.id)
                                      .order_by(CouponLotTerms.version.desc()).limit(1))).scalar_one()
        if last.version != body.base_version:
            raise ConflictError("The terms of this lot were changed by someone else. Reload the page. Nothing was saved.")
        check_terms(body, business_today(), last)
        if snapshot(body) == snapshot(last):
            raise ValidationError("Nothing was changed.")
        await printing.close_unopened(session, lot, actor)
        new = CouponLotTerms(lot_id=lot.id, version=last.version + 1, amount=body.amount, min_bill=body.min_bill,
                             valid_from=body.valid_from, valid_until=body.valid_until, description=body.description,
                             reason=body.reason, created_by=actor)
        session.add(new)
        await session.flush()
        await _touch_unprinted(session, lot.id, body.expected_count, terms_id=new.id, updated_by=actor, updated_at=now())
        await record_audit(session, actor_user_id=actor, action="coupon_lot.terms", entity_type=LOT, entity_id=lot.id,
                           before={**snapshot(last), "version": last.version},
                           after={**snapshot(new), "version": new.version, "lot_no": lot.lot_no,
                                  "coupons": body.expected_count, "reason": body.reason})
        await session.commit()
    except Exception:
        await session.rollback()
        raise


async def edit_note(session: AsyncSession, lot_id: int, note: str, actor: int) -> None:
    """The office note is never printed, so it can always change."""
    try:
        lot = await locked_lot(session, lot_id)
        if lot.note != note:
            before, lot.note, lot.updated_by, lot.updated_at = lot.note, note, actor, now()
            await record_audit(session, actor_user_id=actor, action="coupon_lot.note", entity_type=LOT, entity_id=lot.id,
                               before={"note": before}, after={"note": note, "lot_no": lot.lot_no})
        await session.commit()
    except Exception:
        await session.rollback()
        raise
