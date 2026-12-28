"""Using a coupon on a new sales bill (ERP-DEV-094 phase 9; docs/COUPON_MODULE.md section 5).

The coupon becomes ordinary ₹ line discounts, shared over the items by Sale Value with the ERP's own ``allocate``, and
the existing ``sales.create`` prices, taxes and saves the bill as it always does. The use is recorded inside that one
save: both are stored, or neither.

Locks: the coupon's lot first (as print, edit and cancel do, so none of them can overlap a use), then Sales' own locks
in their usual order. The database allows one open use per coupon as well.
"""
import datetime as dt
from collections.abc import Awaitable
from decimal import Decimal
from typing import TypeVar

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.money import money
from app.common.references import raise_field_errors
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.branches import service as branches
from app.modules.coupons import codes
from app.modules.coupons.lots import COUPON, REFUSED, locked_lot, now, used_on
from app.modules.coupons.models import PRINTED, Coupon, CouponLot, CouponLotTerms, CouponPrintItem, CouponRedemption
from app.modules.coupons.schemas import CouponBill, CouponCheck, CouponOffer, CouponOnBill
from app.modules.dealer_transactions.service import today_rate
from app.modules.inventory.models import Product
from app.modules.sales import pricing
from app.modules.sales import service as sales
from app.modules.sales.models import CUSTOMER, D_LINE, D_NONE, Sale
from app.modules.sales.schemas import SaleCreate
from app.modules.schemes import redemption as scheme_redemption
from app.rbac.models import User


T = TypeVar("T")


class _UsedMeanwhile(Exception):
    """The database refused a second open use of the coupon."""


class _UnknownCode(NotFoundError):
    """No coupon has the typed code."""


class _Unusable(ConflictError):
    """The coupon itself cannot be used, whatever the bill."""


def _refuse(message: str) -> None:
    raise ValidationError(message, details={"field_errors": {"coupon": message}})


def _already_used(bill_no: str) -> ConflictError:
    return _Unusable(f"This coupon was already used on {bill_no}. A coupon works once.")


# ================================================================= rules
async def _find(session: AsyncSession, code: str) -> tuple[Coupon, CouponLotTerms, CouponLot]:
    key = codes.key_of(code)
    row = (await session.execute(
        select(Coupon, CouponLotTerms, CouponLot).join(CouponLotTerms, CouponLotTerms.id == Coupon.terms_id)
        .join(CouponLot, CouponLot.id == Coupon.lot_id).where(Coupon.code_key == key)
        .execution_options(populate_existing=True))).one_or_none() if key else None
    if row is None:
        raise _UnknownCode("No coupon has this code. Check the code and enter it again.")
    return tuple(row)


async def _check_coupon(session: AsyncSession, c: Coupon, t: CouponLotTerms, lot: CouponLot, bill_date: dt.date) -> None:
    """Can this coupon be used today, here, on a bill of this date?"""
    today = business_today()
    if not lot.all_branches and (name := await branches.elsewhere(session, lot.branch_id)):
        raise _Unusable(f"This coupon can be used only at {name}.")
    if c.cancelled_at is not None:
        raise _Unusable("This coupon was cancelled and cannot be used.")
    bill_no = (await used_on(session, [c.id])).get(c.id)
    if bill_no:
        raise _already_used(bill_no)
    if c.print_state != PRINTED:
        raise _Unusable("This coupon was never confirmed as printed, so it cannot be used.")
    if (await session.execute(select(CouponPrintItem.id).where(
            CouponPrintItem.coupon_id == c.id, CouponPrintItem.result.is_(None)))).first():
        raise _Unusable("This coupon is in a reprint nobody has answered yet. Say what came out of the printer first.")
    if today > t.valid_until:
        raise _Unusable(f"This coupon expired on {t.valid_until:%d-%m-%Y}.")
    if today < t.valid_from:
        raise _Unusable(f"This coupon is valid only from {t.valid_from:%d-%m-%Y}.")
    if not t.valid_from <= bill_date <= t.valid_until:
        raise _Unusable(f"The bill date is outside the coupon's dates, {t.valid_from:%d-%m-%Y} to "
                        f"{t.valid_until:%d-%m-%Y}.")


def _check_bill(party_type: str, b2b: bool, discounted: bool, order: bool = False) -> None:
    if order:                            # owner 2026-12-22: an order bill takes no discounts at all
        _refuse("A coupon cannot be used on a Product Order bill.")
    if party_type != CUSTOMER:
        _refuse("Coupons are for retail customers, not for dealers.")
    if b2b:
        _refuse("Coupons cannot be used on a B2B bill.")
    if discounted:
        _refuse("A coupon cannot be combined with another discount. Remove the discount or the coupon.")


def _check_subtotal(t: CouponLotTerms, subtotal: Decimal) -> None:
    amount = money(t.amount)
    if subtotal <= amount:
        _refuse(f"The coupon of {amount:,.2f} must be less than the Subtotal, {subtotal:,.2f}.")
    if t.min_bill is not None and subtotal < money(t.min_bill):
        _refuse(f"This coupon needs a Subtotal of at least {money(t.min_bill):,.2f}; this bill has {subtotal:,.2f}.")


async def _recorded(session: AsyncSession, code: str, actor: User, work: Awaitable[T]) -> T:
    """Runs ``work``; a refusal because of the code or its coupon is recorded with the user and time, then passed on.
    A refusal because of the bill (its amount, party or discount) says nothing about the code and is not recorded."""
    actor_id = actor.id                      # read now: a rollback empties the loaded user
    try:
        return await work
    except (_UnknownCode, _Unusable) as e:
        await session.rollback()
        key = codes.key_of(code)
        found = (await session.execute(
            select(Coupon.id, Coupon.serial, CouponLot.lot_no).join(CouponLot, CouponLot.id == Coupon.lot_id)
            .where(Coupon.code_key == key))).first() if key else None
        await record_audit(session, actor_user_id=actor_id, action=REFUSED, entity_type=COUPON,
                           entity_id=found.id if found else None, after={
                               **({"lot_no": found.lot_no, "serial": found.serial} if found else {"code": codes.masked(key)}),
                               "reason": e.message})
        await session.commit()
        raise


async def check(session: AsyncSession, body: CouponCheck, actor: User) -> CouponOffer:
    """The answer to Apply. Nothing is reserved: everything is checked again when the bill is saved."""
    return await _recorded(session, body.code, actor, _check(session, body))


async def _check(session: AsyncSession, body: CouponCheck) -> CouponOffer:
    _check_bill(body.party_type, body.b2b, body.discount_mode != D_NONE)
    c, t, lot = await _find(session, body.code)
    await _check_coupon(session, c, t, lot, body.bill_date)
    _check_subtotal(t, body.subtotal)
    return CouponOffer(code=c.code, amount=money(t.amount), min_bill=t.min_bill, valid_from=t.valid_from,
                       valid_until=t.valid_until, description=t.description)


async def on_saved_bill(session: AsyncSession, sale_id: int, *, full_codes: bool) -> CouponOnBill | None:
    """The coupon a bill was saved with, also after its cancellation. The code of a used coupon opens nothing, so whoever
    may see the bill sees it; after a cancellation it may work again, so it is hidden as in the lists."""
    row = (await session.execute(
        select(Coupon.code, CouponRedemption.reversed_at).join(Coupon, Coupon.id == CouponRedemption.coupon_id)
        .where(CouponRedemption.sale_id == sale_id).order_by(CouponRedemption.id.desc()))).first()
    if row is None:
        return None
    return CouponOnBill(code=row.code if full_codes or row.reversed_at is None else codes.masked(row.code))


# ================================================================= saving a bill with a coupon
async def _sale_values(session: AsyncSession, bill: SaleCreate, bill_date: dt.date) -> list[Decimal]:
    """Each item's Sale Value, from the same functions Sales uses; it prices the bill again when it saves."""
    pieces = {p.id: p for p in (await session.execute(
        select(Product).where(Product.id.in_([ln.product_id for ln in bill.lines]))
        .execution_options(populate_existing=True))).unique().scalars()}
    rate = bill.silver_rate if bill.silver_rate is not None else await today_rate(session, bill_date)
    errors: dict[str, str] = {}
    out: list[Decimal] = []
    for i, ln in enumerate(bill.lines):
        p = pieces.get(ln.product_id)
        reason = await sales.not_sellable_reason(session, p, f"#{ln.product_id}")
        if reason is None:
            try:
                out.append(sales.price_request_line(p, rate, ln)[0].sale_value)   # an edited price too
            except pricing.PricingError as e:
                reason = str(e)
        if reason:
            errors[f"lines.{i}"] = reason
    raise_field_errors(errors, "Cannot save this bill: ")
    return out


def _discounted(bill: SaleCreate, shares: list[Decimal]) -> SaleCreate:
    """The same bill, each item carrying its share of the coupon as an ordinary ₹ discount."""
    return bill.model_copy(update={"discount_mode": D_LINE, "lines": [
        ln.model_copy(update={"discount_type": pricing.AMOUNT, "discount_value": money(s)})
        for ln, s in zip(bill.lines, shares)]})


def _key_used() -> sales.IdempotencyConflictError:
    return sales.IdempotencyConflictError(
        "This request key was already used for a different bill. Nothing was saved by this request.",
        details={"saved": False})


async def _saved_before(session: AsyncSession, c: Coupon, bill: SaleCreate, key: str, actor: User) -> int | None:
    """The bill this key saved before, if it was this bill with this coupon; refused if it was anything else."""
    sale_id = (await session.execute(select(Sale.id).where(Sale.idempotency_key == key))).scalar_one_or_none()
    if sale_id is None:
        return None
    use = (await session.execute(select(CouponRedemption.id).where(
        CouponRedemption.sale_id == sale_id, CouponRedemption.coupon_id == c.id))).first()
    items = sorted((await sales.load(session, sale_id)).items, key=lambda i: i.line_no)[:len(bill.lines)]
    if use is None or len(items) != len(bill.lines):
        raise _key_used()
    # The shares as first saved: Sales then compares the whole request with the one it stored.
    first = _discounted(bill, [money(i.discount_input or 0) for i in items])
    return (await sales.create(session, first, actor, idempotency_key=key))[0]


async def create_bill(session: AsyncSession, body: CouponBill, actor: User, *,
                      idempotency_key: str | None) -> tuple[int, bool]:
    """Save a new bill with a coupon once per idempotency key. Returns (sale id, replayed)."""
    return await _recorded(session, body.code, actor, _create_bill(session, body, actor, idempotency_key=idempotency_key))


async def _create_bill(session: AsyncSession, body: CouponBill, actor: User, *,
                       idempotency_key: str | None) -> tuple[int, bool]:
    key, bill = sales.check_key(idempotency_key), body.bill
    _check_bill(bill.party_type, bill.b2b, bill.discount_mode != D_NONE or any(
        ln.discount_type is not None or ln.discount_value is not None for ln in bill.lines), bill.order_id is not None)
    # Savings Scheme (Batch C) safeguard: a scheme that waives wastage and making charge is a discount, and a coupon
    # never goes with another discount (coupon rule 7). A plain scheme payment (INR / WEIGHT) is a payment and may.
    if bill.scheme is not None and await scheme_redemption.waives(session, bill.scheme.disbursement_id):
        _refuse("This customer's savings scheme waives wastage and making charge, which is a discount, and a coupon is "
                "never used with another discount. Use either the coupon or the scheme waiver.")
    try:
        c, _, _ = await _find(session, body.code)
        await locked_lot(session, c.lot_id)
        c, terms, lot = await _find(session, body.code)              # read again under the lock
        coupon_id = c.id
        done = await _saved_before(session, c, bill, key, actor)
        if done is not None:
            await session.commit()           # nothing was written: this only lets go of the lock
            return done, True
        bill_date = bill.bill_date or business_today()
        await _check_coupon(session, c, terms, lot, bill_date)
        values = await _sale_values(session, bill, bill_date)
        amount, subtotal = money(terms.amount), money(sum(values, Decimal("0")))
        _check_subtotal(terms, subtotal)

        async def use(sale: Sale) -> None:
            """Sales' last step before its one commit."""
            if (sale.subtotal, sale.line_discount) != (subtotal, amount):
                raise ConflictError("The price of an item changed while this bill was being saved. Nothing was saved; "
                                    "try again.")
            if sale.exchange_excess > 0:
                _refuse(f"The old silver is worth {money(sale.exchange_excess):,.2f} more than the bill after the coupon. "
                        "Remove the coupon to save this bill; the customer keeps it.")
            session.add(CouponRedemption(
                coupon_id=c.id, sale_id=sale.id, amount=amount, eligible_amount=subtotal, customer_id=sale.customer_id,
                employee_id=sale.employee_id, redeemed_by=actor.id, redeemed_at=now()))
            try:
                await session.flush()
            except IntegrityError as e:
                raise _UsedMeanwhile from e
            await record_audit(session, actor_user_id=actor.id, action="coupon.redeem", entity_type=COUPON, entity_id=c.id,
                               after={"lot_no": lot.lot_no, "serial": c.serial, "bill_no": sale.bill_no, "sale_id": sale.id,
                                      "amount": str(amount), "eligible_amount": str(subtotal),
                                      "customer_id": sale.customer_id})

        sale_id, replayed = await sales.create(session, _discounted(bill, pricing.allocate(amount, values)), actor,
                                               idempotency_key=key, before_commit=use)
        if replayed:                         # the key was used at the same moment by a bill without this coupon
            raise _key_used()
        return sale_id, False
    except _UsedMeanwhile:
        await session.rollback()
        raise _already_used((await used_on(session, [coupon_id])).get(coupon_id, "another bill")) from None
    except Exception:
        await session.rollback()
        raise
