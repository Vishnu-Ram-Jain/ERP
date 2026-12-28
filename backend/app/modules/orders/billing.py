"""Delivering a Product Order on a sale bill (owner-approved 2026-12-21).

``sales.service._create`` calls these inside its own transaction and under its locks (purchases ->
bills -> ORDER -> branch -> customer), so the bill, the advance applied, the pieces sold, the
reservations consumed and the order's Delivered status are saved together, or nothing is.

* The bill carries exactly the pieces reserved for the order, all of them, all delivered now.
* Each piece has a final price that INCLUDES GST. GST is worked back once, on their total
  (``pricing.order_totals``); there was no GST on the advance.
* The advance still held (read here, never sent by the client) is applied up to the Net Payable. It
  is not a payment of the bill: that money is in the Day Book on the day it was received. What is
  left over is refunded or kept as Customer Credit.

After delivery the order never reopens: cancelling its bill returns the pieces to normal stock,
unreserved, and the applied advance is settled with the bill's other money (``sales/cancel.py``).
"""
import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.money import money
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.branches import service as branches
from app.modules.customers import ledger as cledger
from app.modules.orders import reservations as res
from app.modules.orders.models import (
    CONSUMED, DELIVERED, IN_PROGRESS, K_ADVANCE, K_REFUND, READY, REPAIR, ProductOrder, ProductOrderEvent, ProductOrderPayment,
    ProductOrderPiece,
)
from app.modules.transfers import guards as transfer_guards

_ZERO = Decimal("0")
SOURCE = "order"           # customer ledger source_type of an advance kept as credit
REFUND = "refund"
CREDIT = "credit"


@dataclass
class Delivery:
    order: ProductOrder
    pieces: list[ProductOrderPiece]
    prices: list[Decimal]
    applied: Decimal = _ZERO
    excess: Decimal = _ZERO
    settlement: str = ""
    refunds: list = field(default_factory=list)
    repair_charge: Decimal | None = None       # a Repair order: the Amount Charged (taxable), no pieces
    scheme_held: Decimal = _ZERO               # Savings Scheme transfers in the advance (Batch C; never money)

    @property
    def is_repair(self) -> bool:
        return self.repair_charge is not None


def refund_errors(refunds, total: Decimal, modes) -> dict[str, str]:
    """Refund rows by mode: a money mode, once each, adding up exactly to ``total``."""
    errors: dict[str, str] = {}
    seen: set[str] = set()
    for i, r in enumerate(refunds):
        if r.mode not in modes:
            errors[f"refunds.{i}"] = f"Choose a refund mode: {', '.join(modes)}."
        elif r.mode in seen:
            errors[f"refunds.{i}"] = f"{r.mode} is entered twice; enter one amount per mode."
        elif r.amount <= 0:
            errors[f"refunds.{i}"] = f"{r.mode}: the amount must be greater than 0."
        seen.add(r.mode)
    added = money(sum((r.amount for r in refunds), _ZERO))
    if not errors and added != total:
        errors["refunds"] = f"The refund rows must add up to {total:,.2f}; they add up to {added:,.2f}."
    return errors


async def prepare(session: AsyncSession, body, party_type: str, party_id: int, day: dt.date,
                  errors: dict[str, str]) -> Delivery | None:
    """Check an order bill (the order is locked). None for a normal bill, which may not send any of
    the order fields."""
    if body.order_id is None:
        if any(ln.order_price is not None for ln in body.lines) or body.advance_excess or body.advance_refunds:
            errors["order_id"] = "Order prices and advances are used only when a Product Order is delivered."
        if body.repair_charge is not None:
            errors["repair_charge"] = "An Amount Charged is entered only on the bill of a Repair order."
        return None
    order = await branches.known(session, await res.load(session, body.order_id))
    if order is None:
        raise NotFoundError("Order not found")
    if name := await branches.elsewhere(session, order.branch_id):
        raise ConflictError(f"{order.order_no} belongs to {name}. Choose {name} at the top of the page to deliver it. Nothing was saved.")
    if order.order_type == REPAIR:
        await transfer_guards.repair_item(session, order, "delivered")
        return await _prepare_repair(session, order, body, party_type, party_id, day, errors)
    if body.repair_charge is not None:
        errors["repair_charge"] = f"{order.order_no} is not a Repair order: its pieces carry the prices."
    if order.status != READY:
        why = {"delivered": "is already delivered", "cancelled": "is cancelled"}.get(
            order.status, "is not Ready to Deliver: some of its pieces are not tagged yet")
        raise ConflictError(f"Product Order {order.order_no} {why}. Nothing was saved.")
    if party_type != "customer" or party_id != order.customer_id:
        errors["customer_id"] = f"This bill delivers {order.order_no}: its customer is {order.customer_name}."
    last_paid = await _last_advance_day(session, order)
    if day < last_paid:
        errors["bill_date"] = f"The bill date cannot be before the order's last advance ({last_paid:%d-%m-%Y})."
    if body.discount_mode != "none" or body.discount_pct is not None or body.final_amount is not None or any(
            ln.discount_type is not None or ln.discount_value is not None for ln in body.lines):
        errors["discount_mode"] = "An order bill has a final price for each piece; discounts are not used on it."
    pieces = await res.active_pieces(session, order.id)
    if {p.product_id for p in pieces} != {ln.product_id for ln in body.lines}:
        errors["lines"] = (f"This bill must carry exactly the pieces reserved for {order.order_no}, all of them. Bill "
                           "other goods separately.")
    if not all(ln.delivered for ln in body.lines):
        errors["lines"] = f"Every piece of {order.order_no} is delivered together with this bill."
    for i, ln in enumerate(body.lines):
        if ln.order_price is None or ln.order_price <= 0:
            errors[f"lines.{i}.order_price"] = "Enter the final price of each piece (including GST, greater than 0)."
    from app.modules.schemes import transfers
    return Delivery(order=order, pieces=pieces, prices=[money(ln.order_price or 0) for ln in body.lines],
                    scheme_held=await transfers.held(session, order.id))


async def _last_advance_day(session: AsyncSession, order: ProductOrder) -> dt.date:
    return (await session.execute(
        select(func.max(ProductOrderEvent.event_date))
        .join(ProductOrderPayment, ProductOrderPayment.event_id == ProductOrderEvent.id)
        .where(ProductOrderPayment.order_id == order.id))).scalar_one_or_none() or order.order_date


async def _prepare_repair(session: AsyncSession, order: ProductOrder, body, party_type: str, party_id: int,
                          day: dt.date, errors: dict[str, str]) -> Delivery:
    """A Repair order's bill (owner 2026-12-22): no piece, no exchange, no discount; one Amount Charged,
    the taxable value, with GST added (the Tax Master's "Repair" rows)."""
    if order.status != IN_PROGRESS:
        why = {"delivered": "is already delivered", "cancelled": "is cancelled"}.get(
            order.status, "is not started yet: use Start Processing first")
        raise ConflictError(f"Repair order {order.order_no} {why}. Nothing was saved.")
    if party_type != "customer" or party_id != order.customer_id:
        errors["customer_id"] = f"This bill delivers {order.order_no}: its customer is {order.customer_name}."
    last_paid = await _last_advance_day(session, order)
    if day < last_paid:
        errors["bill_date"] = f"The bill date cannot be before the order's last advance ({last_paid:%d-%m-%Y})."
    if body.lines:
        errors["lines"] = (f"{order.order_no} is a Repair order: the customer's own item is repaired, so no stock "
                           "piece is billed on it. Bill goods separately.")
    if body.exchange:
        errors["exchange"] = "Old silver exchange is not taken on a repair bill. Bill it separately."
    if body.discount_mode != "none" or body.discount_pct is not None or body.final_amount is not None:
        errors["discount_mode"] = "A repair bill has no discount: enter the Amount Charged agreed with the customer."
    if body.repair_charge is None or body.repair_charge <= 0:
        errors["repair_charge"] = "Enter the Amount Charged for the repair (before GST, greater than 0)."
    return Delivery(order=order, pieces=[], prices=[],
                    repair_charge=money(body.repair_charge) if body.repair_charge else _ZERO)


def settle(d: Delivery, net_payable: Decimal, body, errors: dict[str, str], modes) -> None:
    """How much of the advance the bill uses, and what happens to the rest."""
    held = money(d.order.advance_held)
    if d.scheme_held > net_payable:
        errors["advance_excess"] = (f"The savings scheme transferred to {d.order.order_no} ({d.scheme_held:,.2f}) is more "
                                    f"than this bill ({net_payable:,.2f}). Return the transfer to its disbursement on the "
                                    "order first (it can be transferred again for less), then deliver.")
        return
    d.applied = min(held, net_payable)
    d.excess = money(held - d.applied)
    if d.excess <= 0:
        if body.advance_excess or body.advance_refunds:
            errors["advance_excess"] = "The whole advance is used on this bill; nothing is left to refund or keep."
        return
    if body.advance_excess is None:
        errors["advance_excess"] = (f"{d.excess:,.2f} of the advance is more than the bill needs: choose to refund it "
                                    "or keep it as Customer Credit.")
        return
    d.settlement = body.advance_excess
    if d.settlement == REFUND:
        d.refunds = body.advance_refunds
        for k, v in refund_errors(d.refunds, d.excess, modes).items():
            errors[f"advance_{k}"] = v
    elif body.advance_refunds:
        errors["advance_refunds"] = "Refund rows are entered only when the money is refunded."


async def post_credit(session: AsyncSession, order: ProductOrder, amount: Decimal, day: dt.date, actor: int) -> int:
    """An advance kept as Customer Credit: one append-only ledger entry (Cr)."""
    e = cledger.CustomerLedgerEntry(
        customer_id=order.customer_id, entry_date=day, source_type=SOURCE, source_id=order.id,
        source_ref=order.order_no, operation=cledger.OP_ORDER_CREDIT, amount=amount,
        narration=f"Advance on Product Order {order.order_no} kept as credit", created_by=actor)
    session.add(e)
    await session.flush()
    return e.id


async def complete(session: AsyncSession, d: Delivery, sale, actor: int) -> None:
    """The bill is saved (flushed): use the advance, consume the reservations, deliver the order."""
    o = d.order
    o.status = DELIVERED
    o.delivered_at = dt.datetime.now(dt.timezone.utc)
    o.delivery_branch_id = sale.branch_id
    o.advance_applied = d.applied
    if d.settlement == REFUND:
        o.advance_refunded = money(Decimal(o.advance_refunded) + d.excess)
    elif d.settlement == CREDIT:
        o.advance_credited = money(Decimal(o.advance_credited) + d.excess)
    if d.pieces:
        await res.end(session, o, d.pieces, CONSUMED, actor)
    ev = await res.add_event(session, o, "delivered", actor, day=sale.bill_date, details={
        "sale_id": sale.id, "bill_no": sale.bill_no, "advance_applied": str(d.applied),
        **({"repair_charge": str(d.repair_charge)} if d.is_repair else {}),
        "advance_excess": str(d.excess), "settlement": d.settlement,
        "refunds": [{"mode": r.mode, "amount": str(r.amount)} for r in d.refunds]})
    for r in d.refunds:
        session.add(ProductOrderPayment(order_id=o.id, event_id=ev.id, kind=K_REFUND, mode=r.mode, amount=r.amount,
                                        reference=r.reference))
    if d.settlement == CREDIT:
        await post_credit(session, o, d.excess, sale.bill_date, actor)
    await session.flush()


async def advance_by_mode(session: AsyncSession, order_id: int) -> dict[str, Decimal]:
    """Advance money received less refunds, by mode."""
    out: dict[str, Decimal] = {}
    for kind, mode, amount in (await session.execute(
            select(ProductOrderPayment.kind, ProductOrderPayment.mode, ProductOrderPayment.amount)
            .where(ProductOrderPayment.order_id == order_id).order_by(ProductOrderPayment.id))).all():
        out[mode] = out.get(mode, _ZERO) + (Decimal(amount) if kind == K_ADVANCE else -Decimal(amount))
    return out


async def bill_cancelled(session: AsyncSession, sale, actor: int, reason: str) -> None:
    """The delivery bill was cancelled: recorded on the order, which stays Delivered."""
    if sale.order_id is None:
        return
    order = await res.load(session, sale.order_id)
    await res.add_event(session, order, "bill_cancelled", actor, reason=reason,
                        details={"sale_id": sale.id, "bill_no": sale.bill_no})


async def applied_by_mode(session: AsyncSession, order_id: int) -> dict[str, Decimal]:
    """The advance applied to the delivery bill, by the modes it was received in. Refunds and the
    part kept as credit are taken off; what is left adds up exactly to ``advance_applied``."""
    left = money((await session.get(ProductOrder, order_id)).advance_applied or 0)
    out: dict[str, Decimal] = {}
    # A savings scheme transfer (mode "Chit") is applied first: an excess is always money (``settle``).
    modes = sorted((await advance_by_mode(session, order_id)).items(), key=lambda m: m[0] != "Chit")
    for mode, amount in modes:
        take = min(money(amount), left)
        if take > 0:
            out[mode] = take
            left = money(left - take)
    return out
