"""Savings Scheme, Batch C (R2 §7): a disbursement transferred to a Product Order as an advance, and returned.

* Only to a **New** (not Repair, P9) order that is still open, of **the chit's own customer**.
* A transfer is an advance with mode "Chit" (``product_order_payments.disbursement_entry_id``); the disbursement is
  reduced in the same transaction (lock: product order -> chit -> disbursement), so the value is never available in
  both places. A Weight disbursement is valued at the day's 99.9 rate (grams as on a bill, rounding stored).
* **Return** (order still open): the use is reversed exactly; the order's advance goes down by the same amount (a
  "Chit" refund row, never money).
* Order cancellation returns every open transfer to its disbursement; only the money part is refunded or kept as
  Customer Credit (``orders.service.cancel``). Delivery applies the transfer like any advance; the delivery bill's
  cancellation returns it (``sales.cancel``). No Day Book row for any of these.
"""
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.common.references import raise_field_errors
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.branches import service as branches
from app.modules.orders import reservations as res
from app.modules.orders import service as orders
from app.modules.orders.models import K_ADVANCE, K_REFUND, OPEN_STATUSES, REPAIR, ProductOrder, ProductOrderPayment
from app.modules.schemes import redemption
from app.modules.schemes import service as svc
from app.modules.schemes.models import (
    BASIS_WEIGHT, E_USE, SCHEME_MODE, SRC_ORDER, SchemeDisbursementEntry,
)
from app.modules.schemes.schemas import ReasonIn, TransferIn
from app.rbac.models import User

_ZERO = Decimal("0")


def _open(order: ProductOrder, what: str) -> None:
    if order.order_type == REPAIR:
        raise ConflictError(f"{order.order_no} is a Repair order: a savings scheme is never used for a repair.")
    if order.status not in OPEN_STATUSES:
        raise ConflictError(f"Product Order {order.order_no} is {order.status}; {what}."
                            + (" Cancel its bill to return the scheme." if order.status == "delivered" else ""))


async def transfer(session: AsyncSession, disb_id: int, body: TransferIn, actor: User, *, key: str | None) -> int:
    svc.needs(actor, "scheme:read", "A scheme transfer")
    if await branches.known(session, await session.get(ProductOrder, body.order_id)) is None:
        raise NotFoundError("Product Order not found.")

    async def work(order: ProductOrder, k: str, h: str) -> None:
        _open(order, "no advance can be added to it")
        chit, d = await redemption.locked(session, disb_id)
        errors: dict[str, str] = {}
        redemption.check_use(chit, d, customer_id=order.customer_id, errors=errors, field_name="order_id")
        rate = None
        if d.basis == BASIS_WEIGHT:
            rate = await svc.base_rate(session, business_today())
            if rate is None:
                errors["amount"] = "No 99.9 silver rate is set for today: the grams cannot be valued."
        raise_field_errors(errors, "Cannot transfer: ")
        t = redemption.take(d, body.amount, rate)
        ev = await res.add_event(session, order, "scheme_transfer", actor.id, key=k, req_hash=h, details={
            "advance": str(t.amount), "payments": [{"mode": SCHEME_MODE, "amount": str(t.amount)}],
            "disb_no": d.disb_no, "chit_no": chit.chit_no,
            **({"grams": str(t.grams), "rate": str(t.rate)} if d.basis == BASIS_WEIGHT else {})})
        e = await redemption.record_transfer(session, chit, d, t, order, actor.id, business_today())
        session.add(ProductOrderPayment(order_id=order.id, event_id=ev.id, kind=K_ADVANCE, mode=SCHEME_MODE,
                                        amount=t.amount, reference=d.disb_no, disbursement_entry_id=e.id))
        order.advance_received = money(Decimal(order.advance_received) + t.amount)
    return await orders._write(session, body.order_id, "scheme_transfer", body, actor, key, work)


async def return_transfer(session: AsyncSession, entry_id: int, reason: str, actor: User, *, key: str | None) -> int:
    e0 = await session.get(SchemeDisbursementEntry, entry_id)
    if e0 is None or e0.kind != E_USE or e0.source_type != SRC_ORDER:
        raise NotFoundError("Scheme transfer not found.")

    async def work(order: ProductOrder, k: str, h: str) -> None:
        _open(order, "its scheme transfer cannot be returned")
        await redemption.locked(session, e0.disbursement_id)
        if e0.id not in {e.id for e in await redemption.open_uses(session, SRC_ORDER, order.id)}:
            raise ConflictError("This scheme transfer was already returned.")
        ev = await res.add_event(session, order, "scheme_returned", actor.id, key=k, req_hash=h, reason=reason,
                                 details={"amount": str(money(e0.amount)), "disb_no": e0.reference})
        r = await redemption.reverse(session, e0, reason=f"Returned from {order.order_no}: {reason}", actor=actor.id,
                                     day=business_today())
        session.add(ProductOrderPayment(order_id=order.id, event_id=ev.id, kind=K_REFUND, mode=SCHEME_MODE,
                                        amount=money(e0.amount), reference=e0.reference, disbursement_entry_id=r.id))
        order.advance_refunded = money(Decimal(order.advance_refunded) + money(e0.amount))
    return await orders._write(session, e0.source_id, f"scheme_return:{entry_id}", ReasonIn(reason=reason), actor,
                               key, work)


async def held(session: AsyncSession, order_id: int) -> Decimal:
    """Scheme value held on an order: its open transfers."""
    return money(sum((money(e.amount) for e in await redemption.open_uses(session, SRC_ORDER, order_id)), _ZERO))


async def return_all(session: AsyncSession, order: ProductOrder, event, reason: str, actor: int) -> Decimal:
    """Order cancelled: every open transfer goes back to its disbursement (the caller holds the locks)."""
    back = await redemption.release_source(session, SRC_ORDER, order.id, reason=f"{order.order_no} cancelled: {reason}",
                                           actor=actor, day=business_today())
    total = money(sum((money(r.amount) for r in back), _ZERO))
    if total > 0:
        session.add(ProductOrderPayment(order_id=order.id, event_id=event.id, kind=K_REFUND, mode=SCHEME_MODE,
                                        amount=total, reference=", ".join(sorted({r.reference for r in back}))[:60]))
        order.advance_refunded = money(Decimal(order.advance_refunded) + total)
    return total


async def open_for(session: AsyncSession, customer_id: int):
    """The disbursements a customer can use now, oldest first (the Sales and Order pickers)."""
    from sqlalchemy import select
    from app.modules.schemes.models import DISB_ACTIVE, SchemeChit, SchemeDisbursement
    from app.modules.schemes.schemas import OpenDisbursement
    rows = (await session.execute(
        select(SchemeDisbursement, SchemeChit).join(SchemeChit, SchemeChit.id == SchemeDisbursement.chit_id)
        .where(SchemeChit.customer_id == customer_id, SchemeDisbursement.status == DISB_ACTIVE)
        .order_by(SchemeDisbursement.id))).all()
    rate = await svc.base_rate(session, business_today())
    out = []
    for d, chit in rows:
        weight = d.basis == BASIS_WEIGHT
        grams = redemption.w3(Decimal(d.bonus_left) + Decimal(d.principal_left))
        if money(d.offer_left) <= 0 and grams <= 0:
            continue
        kind = redemption.effective_type(chit, d)
        out.append(OpenDisbursement(
            id=d.id, disb_no=d.disb_no, chit_id=chit.id, chit_no=chit.chit_no, scheme_name=chit.scheme_name,
            basis=d.basis, adjustment_type=kind, waives=kind in redemption.WAIVER_TYPES,
            available_inr=None if weight else redemption.value_of(d, None), available_grams=grams if weight else None,
            offer_left=money(d.offer_left), value_today=redemption.value_of(d, rate) if weight and rate else None,
            rate_today=rate if weight else None))
    return out
