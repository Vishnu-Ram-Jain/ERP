"""Reservations of pieces for Product Orders, and the guards every other module uses.

A reserved piece stays ``in_stock`` (its value and count in stock do not change), but only its own
order may sell it: a normal sale, a Purchase Return, voiding, cancelling its purchase, reversing the
exchange it came back on, and another order are all refused.

Concurrency: reserving a piece and taking it out of stock both write the piece's row first and read
the other side only after that write lock is held (``claim`` here, ``refuse_reserved`` after the
compare-and-set of every other module), so on either engine one of the two always sees the other.
The partial unique index allows one active reservation per piece whatever the caller does.
"""
import datetime as dt

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.inventory.models import Product
from app.modules.orders.models import (
    CONSUMED, IN_PROGRESS, READY, RELEASED, REPAIR, RESERVED, SRC_PURCHASE, ProductOrder, ProductOrderEvent, ProductOrderItem,
    ProductOrderPiece,
)

ENTITY = "product_order"


# ------------------------------------------------------------------ guards for the other modules
async def reserved_for(session: AsyncSession, product_ids) -> dict[int, tuple[int, str]]:
    """{product id: (order id, Order No)} of the pieces held by an active reservation."""
    ids = list({i for i in product_ids if i})
    if not ids:
        return {}
    rows = (await session.execute(
        select(ProductOrderPiece.product_id, ProductOrder.id, ProductOrder.order_no)
        .join(ProductOrder, ProductOrderPiece.order_id == ProductOrder.id)
        .where(ProductOrderPiece.product_id.in_(ids), ProductOrderPiece.status == RESERVED))).all()
    return {r[0]: (r[1], r[2]) for r in rows}


def reserved_message(tag: str, order_no: str) -> str:
    return (f"{tag} is reserved for Product Order {order_no}. Deliver that order, or release the piece on the order "
            "first.")


async def refuse_reserved(session: AsyncSession, product_ids) -> None:
    """Refuse the whole operation if any of these pieces is reserved for an order. Call it AFTER the
    pieces' rows are write-locked (see the module docstring)."""
    held = await reserved_for(session, product_ids)
    if not held:
        return
    tags = dict((await session.execute(select(Product.id, Product.tag_number).where(Product.id.in_(held)))).all())
    msgs = [reserved_message(tags[pid], no) for pid, (_, no) in held.items()]
    raise ConflictError(" ".join(msgs), details={"reserved": [
        {"product_id": pid, "tag_number": tags[pid], "order_id": oid, "order_no": no}
        for pid, (oid, no) in held.items()]})


# ------------------------------------------------------------------ the order's own writes
async def load(session: AsyncSession, order_id: int) -> ProductOrder:
    o = (await session.execute(select(ProductOrder).where(ProductOrder.id == order_id)
                               .execution_options(populate_existing=True))).unique().scalar_one_or_none()
    if o is None:
        raise NotFoundError("Order not found")
    return o


async def locked(session: AsyncSession, order_id: int) -> ProductOrder:
    await lock_row(session, ProductOrder, order_id)
    return await load(session, order_id)


async def add_event(session: AsyncSession, order: ProductOrder, kind: str, actor: int, *, details: dict | None = None,
                    reason: str = "", key: str | None = None, req_hash: str = "",
                    day: dt.date | None = None) -> ProductOrderEvent:
    """One history row (and the audit entry). The caller holds the order's lock."""
    no = int((await session.execute(select(func.coalesce(func.max(ProductOrderEvent.event_no), 0))
                                    .where(ProductOrderEvent.order_id == order.id))).scalar_one()) + 1
    ev = ProductOrderEvent(order_id=order.id, event_no=no, kind=kind, event_date=day or business_today(),
                           idempotency_key=key, request_hash=req_hash, reason=reason, details=details or {},
                           created_by=actor)
    session.add(ev)
    order.updated_by = actor
    await session.flush()
    await record_audit(session, actor_user_id=actor, action=kind, entity_type=ENTITY, entity_id=order.id,
                       after={"order_no": order.order_no, "status": order.status,
                              **({"reason": reason} if reason else {}), **(details or {})})
    return ev


async def reserved_counts(session: AsyncSession, order_id: int) -> dict[int, int]:
    """{order item id: pieces reserved now}."""
    return dict((await session.execute(
        select(ProductOrderPiece.order_item_id, func.count())
        .where(ProductOrderPiece.order_id == order_id, ProductOrderPiece.status == RESERVED)
        .group_by(ProductOrderPiece.order_item_id))).all())


def active_item(order: ProductOrder, item_id: int) -> ProductOrderItem:
    item = next((i for i in order.active_items if i.id == item_id), None)
    if item is None:
        raise ConflictError(f"That item is not on Product Order {order.order_no}.")
    return item


async def order_of_item(session: AsyncSession, item_id: int) -> int:
    oid = (await session.execute(select(ProductOrderItem.order_id).where(ProductOrderItem.id == item_id))
           ).scalar_one_or_none()
    if oid is None:
        raise NotFoundError("That order item was not found.")
    return oid


async def check_taggable(session: AsyncSession, order: ProductOrder, item_id: int, count: int) -> ProductOrderItem:
    """The order item that ``count`` more pieces are for (under the order's lock)."""
    if order.order_type == REPAIR:
        raise ConflictError(f"{order.order_no} is a Repair order: the customer's own item is repaired, so nothing is "
                            "tagged or reserved for it. Nothing was tagged or reserved.")
    if order.status != IN_PROGRESS:
        why = {"ordered": "is not started yet; use Start Processing first", "ready": "already has every piece it needs",
               "delivered": "is already delivered", "cancelled": "is cancelled"}[order.status]
        raise ConflictError(f"Product Order {order.order_no} {why}. Nothing was tagged or reserved.")
    item = active_item(order, item_id)
    left = item.qty - (await reserved_counts(session, order.id)).get(item.id, 0)
    if count > left:
        raise ConflictError(f"{order.order_no} needs only {left} more piece(s) of \"{item.label}\"; {count} were "
                            "given. Tag any extra pieces separately, without the order.")
    return item


async def claim(session: AsyncSession, order: ProductOrder, item: ProductOrderItem, products: list[Product],
                source: str, actor: int, *, acquisition_id: int | None = None) -> None:
    """Reserve these in-stock pieces for the item. The caller holds the order's lock and has checked
    the quantity (``check_taggable``)."""
    for p in products:
        res = await session.execute(
            update(Product).where(Product.id == p.id, Product.status == "in_stock", Product.is_deleted.is_(False))
            .values(updated_by=actor).execution_options(synchronize_session=False))
        if res.rowcount != 1:
            raise ConflictError(f"{p.tag_number} is no longer in stock. Nothing was reserved.")
    await refuse_reserved(session, [p.id for p in products])
    for p in products:
        session.add(ProductOrderPiece(order_id=order.id, order_item_id=item.id, product_id=p.id, source=source,
                                      acquisition_id=acquisition_id, status=RESERVED, reserved_by=actor))
        await record_audit(session, actor_user_id=actor, action="reserved", entity_type="product", entity_id=p.id,
                           after={"order_no": order.order_no, "order_id": order.id})
    await session.flush()


async def active_pieces(session: AsyncSession, order_id: int) -> list[ProductOrderPiece]:
    return list((await session.execute(
        select(ProductOrderPiece).where(ProductOrderPiece.order_id == order_id, ProductOrderPiece.status == RESERVED)
        .order_by(ProductOrderPiece.order_item_id, ProductOrderPiece.id))).scalars())


async def end(session: AsyncSession, order: ProductOrder, pieces: list[ProductOrderPiece], status: str, actor: int,
              reason: str = "") -> None:
    """Close reservations: ``consumed`` (sold on the order's bill) or ``released``."""
    now = dt.datetime.now(dt.timezone.utc)
    for r in pieces:
        r.status, r.ended_by, r.ended_at, r.end_reason = status, actor, now, reason
        if status == RELEASED:
            await record_audit(session, actor_user_id=actor, action="reservation_released", entity_type="product",
                               entity_id=r.product_id, before={"order_no": order.order_no},
                               after={"order_no": None, "reason": reason})
    await session.flush()


async def refresh_status(session: AsyncSession, order: ProductOrder) -> bool:
    """In Progress <-> Ready to Deliver, from the pieces reserved now. True when it changed. A Repair
    order has no pieces: it stays In Progress until its bill is saved."""
    if order.status not in (IN_PROGRESS, READY) or order.order_type == REPAIR:
        return False
    have = await reserved_counts(session, order.id)
    ready = bool(order.active_items) and all(have.get(i.id, 0) >= i.qty for i in order.active_items)
    new = READY if ready else IN_PROGRESS
    changed = new != order.status
    order.status = new
    return changed


async def order_refs(session: AsyncSession, products) -> dict[int, dict]:
    """What the Inventory screens show: the order each piece is reserved for or was sold on
    (``linked_order``) and the order it was acquired for (``source_order``)."""
    products = list(products)
    ids = [p.id for p in products]
    out: dict[int, dict] = {i: {} for i in ids}
    if not ids:
        return out
    rows = (await session.execute(
        select(ProductOrderPiece.product_id, ProductOrderPiece.status, ProductOrder.id, ProductOrder.order_no)
        .join(ProductOrder, ProductOrderPiece.order_id == ProductOrder.id)
        .where(ProductOrderPiece.product_id.in_(ids), ProductOrderPiece.status.in_((RESERVED, CONSUMED)))
        .order_by(ProductOrderPiece.id))).all()
    on_order_bill = {p.id for p in products if p.status == "sold"}
    for pid, status, oid, no in rows:
        if status == RESERVED or pid in on_order_bill:
            out[pid]["linked_order"] = {"id": oid, "order_no": no, "reserved": status == RESERVED}
    items = {p.order_item_id for p in products if p.order_item_id}
    if items:
        src = {r[0]: {"id": r[1], "order_no": r[2]} for r in (await session.execute(
            select(ProductOrderItem.id, ProductOrder.id, ProductOrder.order_no)
            .join(ProductOrder, ProductOrderItem.order_id == ProductOrder.id)
            .where(ProductOrderItem.id.in_(items)))).all()}
        for p in products:
            if p.order_item_id:
                out[p.id]["source_order"] = src.get(p.order_item_id)
    return out
