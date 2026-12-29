"""Product Orders: create, change, advances, reservations, cancellation, lists (owner-approved 2026-12-21).

Workflow: Ordered -> In Progress (Start Processing) -> Ready to Deliver (automatically, once every
piece is reserved) -> Delivered (automatically, when the delivery bill is saved: ``billing.py``).
Opening a screen changes nothing. An order can be cancelled any time before delivery.

Money. An advance (> 0 with the order; more may follow) is money held for the customer: not revenue,
no GST, not in the customer ledger. It ends exactly one of three ways: applied to the delivery bill,
refunded, or kept as Customer Credit (then, and only then, a ledger entry). The shop keeps nothing
of a cancelled order's advance.

Locks: purchase -> bill -> order -> branch -> customer -> piece. Every write needs an
``Idempotency-Key``, kept on the order's history row.
"""
import datetime as dt
import hashlib
import json
from decimal import Decimal

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.list_query import ListParams, apply_list_query, ilike, paginate
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import Ref as RefCheck
from app.common.references import raise_field_errors, reference_errors
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.uploads import discard, has_file
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.customers.models import Customer
from app.modules.dealers.models import Dealer
from app.modules.hsn_codes import service as hsn_codes
from app.modules.instance import numbers
from app.modules.inventory.models import IN_TRANSIT, Product
from app.modules.itc import bills as gst_bills
from app.modules.itc.models import ORDER
from app.modules.metal_rates.models import Purity
from app.modules.orders import billing
from app.modules.orders import places
from app.modules.orders import reservations as res
from app.modules.orders.models import (
    ACQ_ACTIVE, CANCELLED, DELIVERED, IN_PROGRESS, K_ADVANCE, K_REFUND, NEW, OPEN_STATUSES, ORDERED, READY, RELEASED,
    REPAIR, RESERVED, SRC_STOCK, ProductOrder, ProductOrderAcquisition, ProductOrderAcquisitionPayment, ProductOrderEvent,
    ProductOrderItem, ProductOrderPayment, ProductOrderPiece,
)
from app.modules.orders.schemas import (
    AcquisitionOut, AdvanceIn, DeliveryContext, DeliveryLine, LinkIn, MakerIn, OrderBillOut, OrderCancel, OrderCreate,
    OrderDashboard, OrderDetail, OrderEventOut, OrderItemOut, OrderPaymentOut, OrderPieceOut, OrderReceipt,
    OrderReceiptItem, OrderRow, OrderSummary, OrderUpdate, ReleaseIn,
)
from app.modules.print_settings import service as print_settings
from app.modules.product_categories.models import ProductCategory
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.purchases.models import Purchase
from app.modules.sales import service as sales
from app.modules.sales.models import Sale
from app.modules.sales.schemas import InvoiceSeller, ModeAmount
from app.modules.transfers import guards as transfer_guards
from app.rbac.models import User

_ZERO = Decimal("0")
DUE_SOON_DAYS = 3


# ------------------------------------------------------------------ helpers
def _hash(kind: str, order_id: int | None, body) -> str:
    fields = body.model_dump(mode="json") if body is not None else None
    if fields is not None and fields.get("gst_bill", "") is None:
        del fields["gst_bill"]                 # counts only when used, so other bodies hash as they always did
    data = {"kind": kind, "order": order_id, "body": fields}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def replay_event(session: AsyncSession, key: str, req_hash: str, actor: int) -> ProductOrderEvent | None:
    ev = (await session.execute(select(ProductOrderEvent).where(ProductOrderEvent.idempotency_key == key)
                                .execution_options(populate_existing=True))).scalar_one_or_none()
    if ev is None:
        return None
    if ev.created_by != actor or ev.request_hash != req_hash:
        raise sales.IdempotencyConflictError(
            "This request key was already used for a different action. Nothing was done by this request.",
            details={"saved": False})
    return ev


async def undo_all(session: AsyncSession, actor: User) -> None:
    """Roll back, and load the user again (a rollback expires it; the caller still reads its rights)."""
    await session.rollback()
    await session.refresh(actor)


async def _write(session: AsyncSession, order_id: int, kind: str, body, user: User, key: str | None, work,
                 *, before_lock=None) -> int:
    """Run ``work(order, key, hash)`` once per key, under the order's lock, and commit."""
    actor = user.id
    key = sales.check_key(key)
    req_hash = _hash(kind, order_id, body)
    if await replay_event(session, key, req_hash, actor) is not None:
        return order_id
    try:
        if before_lock is not None:
            await before_lock()
        order = await res.locked(session, order_id)
        if await replay_event(session, key, req_hash, actor) is not None:      # re-checked under the lock
            await undo_all(session, user)
            return order_id
        await work(order, key, req_hash)
        await session.commit()
    except IntegrityError:
        await undo_all(session, user)
        if await replay_event(session, key, req_hash, actor) is not None:
            return order_id
        raise
    return order_id


def _payments(rows, errors: dict[str, str]) -> Decimal:
    """Money rows received: a money mode, once each, above 0. Returns the total."""
    seen: set[str] = set()
    total = _ZERO
    for i, p in enumerate(rows):
        if p.mode not in sales.MONEY_MODES:
            errors[f"payments.{i}"] = f"Choose a payment mode: {', '.join(sales.MONEY_MODES)}."
        elif p.mode in seen:
            errors[f"payments.{i}"] = f"{p.mode} is entered twice; enter one amount per payment mode."
        elif p.amount <= 0:
            errors[f"payments.{i}"] = f"{p.mode}: the amount must be greater than 0."
        seen.add(p.mode)
        total += p.amount
    return money(total)


def _add_payments(session: AsyncSession, order: ProductOrder, event: ProductOrderEvent, kind: str, rows) -> None:
    for p in rows:
        session.add(ProductOrderPayment(order_id=order.id, event_id=event.id, kind=kind, mode=p.mode, amount=p.amount,
                                        reference=p.reference))


def _modes(rows) -> list[dict]:
    return [{"mode": p.mode, "amount": str(money(p.amount))} for p in rows]


def _require_open(order: ProductOrder, what: str) -> None:
    if order.status not in OPEN_STATUSES:
        raise ConflictError(f"Product Order {order.order_no} is {order.status}; {what}.")


async def _check_items(session: AsyncSession, items, errors: dict[str, str]) -> list[tuple[str, str]]:
    """Category / Subcategory names of each item, with the field errors of the ones not available."""
    refs = []
    for i, it in enumerate(items):
        refs += [RefCheck(f"items.{i}.category_id", f"Item {i + 1}: Category", ProductCategory, it.category_id),
                 RefCheck(f"items.{i}.subcategory_id", f"Item {i + 1}: Subcategory", ProductSubcategory,
                          it.subcategory_id),
                 RefCheck(f"items.{i}.purity_id", f"Item {i + 1}: Purity", Purity, it.purity_id)]
    errors.update(await reference_errors(session, refs))
    names = []
    for i, it in enumerate(items):
        cat = await session.get(ProductCategory, it.category_id)
        sub = await session.get(ProductSubcategory, it.subcategory_id)
        purity = await session.get(Purity, it.purity_id) if it.purity_id else None
        if cat and sub and sub.category_id is not None and sub.category_id != cat.id:
            errors[f"items.{i}.subcategory_id"] = (f"Item {i + 1}: Subcategory '{sub.name}' does not belong to "
                                                   f"Category '{cat.name}'.")
        if cat and purity and cat.product_type_id and purity.product_type_id != cat.product_type_id:
            errors[f"items.{i}.purity_id"] = f"Item {i + 1}: that purity is not one of '{cat.name}'."
        names.append((cat.name if cat else "", sub.name if sub else ""))
    return names


async def _employee(session: AsyncSession, employee_id: int | None, errors: dict[str, str], branch_id: int | None = None):
    return await sales.employee_for(session, employee_id, errors, branch_id=branch_id) if employee_id is not None else None


def _fill(row: ProductOrderItem, it, names: tuple[str, str]) -> None:
    for f in ("description", "transaction_type", "category_id", "subcategory_id", "purity_id", "size", "qty",
              "approx_wt", "instructions"):
        setattr(row, f, getattr(it, f))
    row.estimate = money(it.estimate)
    row.category_name, row.subcategory_name = names


# ------------------------------------------------------------------ create / change
async def create(session: AsyncSession, body: OrderCreate, actor: User, *, idempotency_key: str | None) -> tuple[int, bool]:
    """Save an order with its first advance, once per key. Returns (id, replayed)."""
    key = sales.check_key(idempotency_key)
    req_hash = _hash("created", None, body)
    if (done := await replay_event(session, key, req_hash, actor.id)) is not None:
        return done.order_id, True
    try:
        bid = await branches.new_work_id(session)
        await lock_row(session, Branch, bid, "code")
        await lock_row(session, Customer, body.customer_id, "updated_at")
        if (done := await replay_event(session, key, req_hash, actor.id)) is not None:
            order_id = done.order_id
            await undo_all(session, actor)
            return order_id, True
        today = business_today()
        party = await sales.load_party(session, sales.CUSTOMER, body.customer_id, None)
        errors: dict[str, str] = {}
        if body.delivery_date < today:
            errors["delivery_date"] = "The delivery date cannot be before today."
        if any(i.id is not None for i in body.items):
            errors["items"] = "A new order's items have no id."
        advance = _payments(body.payments, errors)
        if advance <= 0 and not errors:     # New and Repair alike (owner's final review 2026-12-22)
            errors["payments"] = "An order needs an advance greater than 0."
        employee = await _employee(session, body.employee_id, errors)
        names = await _check_items(session, body.items, errors)
        raise_field_errors(errors, "Cannot save this order: ")

        order = ProductOrder(
            order_no=await numbers.issue(session, numbers.ORDER, today, bid), order_date=today, delivery_date=body.delivery_date,
            branch_id=bid, item_branch_id=bid if body.order_type == REPAIR else None, status=ORDERED, order_type=body.order_type, customer_id=party.id, customer_name=party.name,
            customer_mobile=party.mobile, customer_address=party.address,
            employee_id=employee.id if employee else None, employee_name=employee.name if employee else "",
            remark=body.remark, estimate_total=money(sum((i.estimate for i in body.items), _ZERO)),
            advance_received=advance, created_by=actor.id, updated_by=actor.id)
        session.add(order)
        await session.flush()
        for n, (it, nm) in enumerate(zip(body.items, names), start=1):
            row = ProductOrderItem(order_id=order.id, line_no=n, is_active=True)
            _fill(row, it, nm)
            session.add(row)
        ev = await res.add_event(session, order, "created", actor.id, key=key, req_hash=req_hash, details={
            "customer": order.customer_name, "order_type": order.order_type, "items": len(body.items), "estimate": str(order.estimate_total),
            "advance": str(advance), "payments": _modes(body.payments)})
        _add_payments(session, order, ev, K_ADVANCE, body.payments)
        await session.commit()
        return order.id, False
    except IntegrityError:
        await undo_all(session, actor)
        if (done := await replay_event(session, key, req_hash, actor.id)) is not None:
            return done.order_id, True
        raise


def _item_text(i) -> str:
    return f"{i.qty} x {i.description or i.subcategory_name}, estimate {money(i.estimate)}"


async def update(session: AsyncSession, order_id: int, body: OrderUpdate, actor: User, *, idempotency_key: str | None) -> int:
    """Correct an open order. The customer never changes (cancel and order again). An item keeps at
    least the pieces already reserved for it; lowering a quantity can make the order ready, raising
    one takes it back to In Progress."""
    async def work(order: ProductOrder, key: str, req_hash: str) -> None:
        _require_open(order, "it can no longer be changed")
        errors: dict[str, str] = {}
        if body.delivery_date < order.order_date:
            errors["delivery_date"] = "The delivery date cannot be before the order date."
        employee = None
        if body.employee_id is not None and body.employee_id != order.employee_id:
            employee = await _employee(session, body.employee_id, errors, order.branch_id)
        names = await _check_items(session, body.items, errors)
        errors.update(await reference_errors(session, [
            RefCheck("maker_dealer_id", "Dealer", Dealer, body.maker_dealer_id)]))
        current = {i.id: i for i in order.active_items}
        have = await res.reserved_counts(session, order.id)
        sent = [i.id for i in body.items if i.id is not None]
        if len(set(sent)) != len(sent) or any(i not in current for i in sent):
            errors["items"] = "The order's items changed meanwhile. Reload the order and try again."
        for n, it in enumerate(body.items):
            if it.id in current and it.qty < have.get(it.id, 0):
                errors[f"items.{n}.qty"] = (f"Item {n + 1}: {have[it.id]} piece(s) are already reserved. Release a "
                                            "piece before lowering the quantity.")
        dropped = [i for k, i in current.items() if k not in set(sent)]
        for i in dropped:
            if have.get(i.id, 0):
                errors["items"] = f"\"{i.label}\" has reserved pieces. Release them before removing the item."
        raise_field_errors(errors, "Cannot save this order: ")

        before = {"delivery_date": order.delivery_date.isoformat(), "employee": order.employee_name,
                  "remark": order.remark, "maker": order.maker_name, "maker_dealer_id": order.maker_dealer_id,
                  "progress_note": order.progress_note, "items": [_item_text(i) for i in order.active_items]}
        order.delivery_date, order.remark = body.delivery_date, body.remark
        if body.employee_id is None:
            order.employee_id, order.employee_name = None, ""
        elif employee is not None:
            order.employee_id, order.employee_name = employee.id, employee.name
        order.maker_dealer_id, order.maker_name = body.maker_dealer_id, body.maker_name
        order.progress_note = body.progress_note
        for i in dropped:
            i.is_active = False
        next_line = max((i.line_no for i in order.items), default=0)
        for it, nm in zip(body.items, names):
            row = current.get(it.id) if it.id else None
            if row is None:
                next_line += 1
                row = ProductOrderItem(line_no=next_line, is_active=True)
                order.items.append(row)
            _fill(row, it, nm)
        await session.flush()
        order.estimate_total = money(sum((Decimal(i.estimate) for i in order.active_items), _ZERO))
        await res.refresh_status(session, order)
        after = {"delivery_date": order.delivery_date.isoformat(), "employee": order.employee_name,
                 "remark": order.remark, "maker": order.maker_name, "maker_dealer_id": order.maker_dealer_id,
                 "progress_note": order.progress_note, "items": [_item_text(i) for i in order.active_items]}
        changed = {k: [before[k], after[k]] for k in after if before[k] != after[k]}
        await res.add_event(session, order, "updated", actor.id, key=key, req_hash=req_hash,
                            details={"changes": changed, "order_status": order.status})
    return await _write(session, order_id, "updated", body, actor, idempotency_key, work)


async def start(session: AsyncSession, order_id: int, body: MakerIn, actor: User, *, idempotency_key: str | None) -> int:
    async def work(order: ProductOrder, key: str, req_hash: str) -> None:
        if order.status != ORDERED:
            raise ConflictError(f"Product Order {order.order_no} is already started.")
        errors = await reference_errors(session, [RefCheck("maker_dealer_id", "Dealer", Dealer, body.maker_dealer_id)])
        raise_field_errors(errors)
        order.maker_dealer_id, order.maker_name = body.maker_dealer_id, body.maker_name
        order.progress_note = body.progress_note
        order.status = IN_PROGRESS
        await res.add_event(session, order, "started", actor.id, key=key, req_hash=req_hash,
                            details={"maker": body.maker_name, "note": body.progress_note})
    return await _write(session, order_id, "started", body, actor, idempotency_key, work)


async def add_advance(session: AsyncSession, order_id: int, body: AdvanceIn, actor: User, *,
                      idempotency_key: str | None) -> int:
    async def work(order: ProductOrder, key: str, req_hash: str) -> None:
        _require_open(order, "no more advance can be taken on it")
        errors: dict[str, str] = {}
        total = _payments(body.payments, errors)
        raise_field_errors(errors, "Cannot save this advance: ")
        order.advance_received = money(Decimal(order.advance_received) + total)
        ev = await res.add_event(session, order, "advance", actor.id, key=key, req_hash=req_hash,
                                 details={"advance": str(total), "payments": _modes(body.payments)})
        _add_payments(session, order, ev, K_ADVANCE, body.payments)
    return await _write(session, order_id, "advance", body, actor, idempotency_key, work)


# ------------------------------------------------------------------ reservations
async def link_piece(session: AsyncSession, order_id: int, body: LinkIn, actor: User, *, idempotency_key: str | None) -> int:
    """Reserve a piece already in stock for an order item. The piece keeps its Tag Number, source and
    Purchase Value; no money moves."""
    async def piece() -> Product | None:
        return (await session.execute(
            select(Product).where(func.upper(Product.tag_number) == body.tag_number.upper())
            .execution_options(populate_existing=True))).unique().scalar_one_or_none()

    async def purchases_first() -> None:
        pid = (await session.execute(select(Product.id).where(
            func.upper(Product.tag_number) == body.tag_number.upper()))).scalar_one_or_none()
        for p in await sales._purchase_ids(session, [pid]) if pid else []:
            await lock_row(session, Purchase, p, "updated_at")

    async def work(order: ProductOrder, key: str, req_hash: str) -> None:
        item = await res.check_taggable(session, order, body.order_item_id, 1)
        p = await piece()
        reason = await sales.not_sellable_reason(session, p, body.tag_number)
        if reason:
            if await branches.known(session, p) is None:
                raise NotFoundError(reason)
            raise ConflictError(reason)
        await res.claim(session, order, item, [p], SRC_STOCK, actor.id)
        await res.refresh_status(session, order)
        await res.add_event(session, order, "linked", actor.id, key=key, req_hash=req_hash, details={
            "item": item.label, "tags": [p.tag_number], "order_status": order.status})
    return await _write(session, order_id, "linked", body, actor, idempotency_key, work, before_lock=purchases_first)


async def release_piece(session: AsyncSession, order_id: int, body: ReleaseIn, actor: User, *,
                        idempotency_key: str | None) -> int:
    """Take a piece off the order (correction). The piece and its Tag Number stay in normal stock; the
    order goes back to In Progress when it is short."""
    async def work(order: ProductOrder, key: str, req_hash: str) -> None:
        _require_open(order, "its pieces can no longer be released")
        held = [r for r in await res.active_pieces(session, order.id) if r.product_id == body.product_id]
        if not held:
            raise ConflictError(f"That piece is not reserved for {order.order_no}.")
        tag = (await session.get(Product, body.product_id)).tag_number
        await res.end(session, order, held, RELEASED, actor.id, body.reason)
        await res.refresh_status(session, order)
        await res.add_event(session, order, "released", actor.id, key=key, req_hash=req_hash, reason=body.reason,
                            details={"tags": [tag], "order_status": order.status})
    return await _write(session, order_id, "released", body, actor, idempotency_key, work)


# ------------------------------------------------------------------ cancel
async def cancel(session: AsyncSession, order_id: int, body: OrderCancel, actor: User, *, idempotency_key: str | None) -> int:
    """Cancel before delivery: the whole advance held is refunded or kept as Customer Credit; the
    reservations end. The pieces, their Tag Numbers, source, Purchase Value and what was paid for them
    stay exactly as they are, and they can be sold normally."""
    async def work(order: ProductOrder, key: str, req_hash: str) -> None:
        if order.status == DELIVERED:
            raise ConflictError(f"Product Order {order.order_no} is delivered. Cancel or edit its sale bill instead.")
        _require_open(order, "it cannot be cancelled again")
        await transfer_guards.repair_item(session, order, "cancelled", settled_too=True)
        from app.modules.schemes import redemption, transfers
        await redemption.lock_sources(session, [(redemption.SRC_ORDER, order.id)])     # order -> chit -> disbursement
        await lock_row(session, Customer, order.customer_id, "updated_at")
        # Savings Scheme (Batch C): a scheme transfer goes back to its disbursement; only money is settled here.
        scheme_held = await transfers.held(session, order.id)
        held = money(order.advance_held - scheme_held)
        errors: dict[str, str] = {}
        if held > 0 and body.settlement is None:
            errors["settlement"] = f"Choose to refund the advance of {held:,.2f} or keep it as Customer Credit."
        elif body.settlement == billing.REFUND:
            errors.update(billing.refund_errors(body.refunds, held, sales.MONEY_MODES))
        elif body.refunds:
            errors["refunds"] = "Refund rows are entered only when the money is refunded."
        raise_field_errors(errors, "Cannot cancel this order: ")
        pieces = await res.active_pieces(session, order.id)
        tags = list((await session.execute(select(Product.tag_number).where(
            Product.id.in_([p.product_id for p in pieces])).order_by(Product.tag_number))).scalars()) if pieces else []
        await res.end(session, order, pieces, RELEASED, actor.id, f"Order cancelled: {body.reason}")
        order.status = CANCELLED
        order.cancelled_at = dt.datetime.now(dt.timezone.utc)
        order.cancelled_by, order.cancel_reason = actor.id, body.reason
        if body.settlement == billing.REFUND:
            order.advance_refunded = money(Decimal(order.advance_refunded) + held)
        elif held > 0:
            order.advance_credited = money(Decimal(order.advance_credited) + held)
        ev = await res.add_event(session, order, "cancelled", actor.id, key=key, req_hash=req_hash, reason=body.reason,
                                 details={"advance": str(held), "settlement": body.settlement or "",
                                          "refunds": _modes(body.refunds), "released": tags,
                                          **({"scheme_returned": str(scheme_held)} if scheme_held > 0 else {})})
        if scheme_held > 0:
            await transfers.return_all(session, order, ev, body.reason, actor.id)
        if body.settlement == billing.REFUND:
            _add_payments(session, order, ev, K_REFUND, body.refunds)
        elif held > 0:
            await billing.post_credit(session, order, held, ev.event_date, actor.id)
    return await _write(session, order_id, "cancelled", body, actor, idempotency_key, work)


async def set_photo(session: AsyncSession, order_id: int, path: str, actor: int) -> None:
    order = await res.locked(session, order_id)
    _require_open(order, "its photo can no longer be changed")
    old, order.photo_path = order.photo_path, path
    await res.add_event(session, order, "photo", actor, details={"replaced": bool(old)})
    await session.commit()
    if old:
        discard(old)


# ------------------------------------------------------------------ reading
def _pending_status(o: ProductOrder, today: dt.date) -> int | None:
    return (o.delivery_date - today).days if o.status in OPEN_STATUSES else None


async def _rows(session: AsyncSession, orders: list[ProductOrder]) -> list[dict]:
    ids = [o.id for o in orders]
    today = business_today()
    have = dict((await session.execute(
        select(ProductOrderPiece.order_id, func.count())
        .where(ProductOrderPiece.order_id.in_(ids), ProductOrderPiece.status != RELEASED)
        .group_by(ProductOrderPiece.order_id))).all()) if ids else {}
    bills = {s.order_id: s for s in (await session.execute(
        select(Sale.order_id, Sale.id, Sale.bill_no, Sale.status, Sale.bill_total, Sale.amount_due, Sale.branch_id).where(Sale.order_id.in_(ids)))).all()} if ids else {}
    names, own = await branches.names(session), await branches.own(session)
    out = []
    for o in orders:
        items = o.active_items
        bill = bills.get(o.id)
        out.append(dict(
            id=o.id, order_no=o.order_no, order_date=o.order_date, delivery_date=o.delivery_date, status=o.status,
            order_type=o.order_type,
            customer_id=o.customer_id, customer_name=o.customer_name, customer_mobile=o.customer_mobile,
            employee_name=o.employee_name,
            summary=", ".join(f"{i.label} x{i.qty}" if i.qty > 1 else i.label for i in items),
            qty=sum(i.qty for i in items), tagged=have.get(o.id, 0), estimate_total=money(o.estimate_total),
            advance_received=money(o.advance_received), advance_held=money(o.advance_held),
            balance=money(max(Decimal(o.estimate_total) - o.advance_held, _ZERO)) if o.status in OPEN_STATUSES
            else money(bill.amount_due) if bill is not None and bill.status != "cancelled" else money(0),
            days_left=_pending_status(o, today), sale_id=bill.id if bill and bill.branch_id in own else None,
            bill_no=bill.bill_no if bill else "", bill_status=bill.status if bill else "",
            bill_total=money(bill.bill_total) if bill else None,
            created_at=o.created_at, branch_id=o.branch_id, branch_name=names.get(o.branch_id, "")))
    return out


BUCKETS = ("overdue", "today", "soon")


def _bucket(name: str, today: dt.date):
    due = {"overdue": ProductOrder.delivery_date < today, "today": ProductOrder.delivery_date == today,
           "soon": and_(ProductOrder.delivery_date > today,
                        ProductOrder.delivery_date <= today + dt.timedelta(days=DUE_SOON_DAYS))}[name]
    return and_(ProductOrder.status.in_(OPEN_STATUSES), due)


async def list_orders(session: AsyncSession, params: ListParams, *, status: str | None = None, due: str | None = None,
                      customer_id: int | None = None, employee_id: int | None = None, date_from: dt.date | None = None,
                      date_to: dt.date | None = None, order_type: str | None = None, from_others: bool = False):
    """``from_others``: instead of the branch's own orders those of other branches with goods or money here, or delivered here.
    ``status``: one status or "open". ``date_from`` / ``date_to``: the delivery date. ``order_type``:
    "new" or "repair" (both when not given)."""
    if date_from and date_to and date_from > date_to:
        raise ValidationError("From date must be on or before To date.", details={"field": "date_from"})
    O = ProductOrder
    held = O.advance_received - O.advance_refunded - O.advance_credited - O.advance_applied
    seen = await branches.seen(session)
    stmt = select(O).where(and_(O.branch_id.not_in(seen), places.works_there(seen)) if from_others else O.branch_id.in_(seen))
    if status == "open":
        stmt = stmt.where(O.status.in_(OPEN_STATUSES))
    elif status:
        stmt = stmt.where(O.status == status)
    if due:
        stmt = stmt.where(_bucket(due, business_today()))
    for col, v in ((O.customer_id, customer_id), (O.employee_id, employee_id), (O.order_type, order_type)):
        if v:
            stmt = stmt.where(col == v)
    if date_from:
        stmt = stmt.where(O.delivery_date >= date_from)
    if date_to:
        stmt = stmt.where(O.delivery_date <= date_to)
    if params.search and params.search.strip():
        q = params.search
        named = select(ProductOrderItem.order_id).where(ProductOrderItem.is_active.is_(True), or_(
            ilike(ProductOrderItem.description, q), ilike(ProductOrderItem.category_name, q),
            ilike(ProductOrderItem.subcategory_name, q)))
        stmt = stmt.where(or_(ilike(O.order_no, q), ilike(O.customer_name, q), ilike(O.customer_mobile, q),
                              O.id.in_(named)))
        params = params.model_copy(update={"search": None})
    qty = (select(func.sum(ProductOrderItem.qty)).where(ProductOrderItem.order_id == O.id,
                                                        ProductOrderItem.is_active.is_(True))
           .correlate(O).scalar_subquery())
    stage = case({ORDERED: 1, IN_PROGRESS: 2, READY: 3, DELIVERED: 4, CANCELLED: 5}, value=O.status)
    open_ = O.status.in_(OPEN_STATUSES)
    # Delivered: what is still due on the (active) delivery bill, and the bill's total.
    bill_due = func.coalesce(select(Sale.amount_due).where(Sale.order_id == O.id, Sale.status != "cancelled")
                             .correlate(O).scalar_subquery(), 0)
    bill_total = select(Sale.bill_total).where(Sale.order_id == O.id).correlate(O).scalar_subquery()
    stmt = apply_list_query(
        stmt, {"order_no": O.order_no, "order_date": O.order_date, "delivery_date": O.delivery_date,
               "customer_name": O.customer_name, "customer_mobile": O.customer_mobile,
               "employee_name": O.employee_name, "estimate_total": O.estimate_total, "created_at": O.created_at},
        params, tiebreak=O.id,
        sorts={"status": stage, "qty": qty, "advance_held": held, "advance_received": O.advance_received,
               "balance": case((and_(open_, O.estimate_total > held), O.estimate_total - held), else_=bill_due),
               "bill_total": bill_total})
    if not params.sort_by:
        # Open orders first, nearest delivery first; then the newest of the others.
        stmt = stmt.order_by(None).order_by(case((open_, 0), else_=1), case((open_, O.delivery_date)), O.id.desc())
    page = await paginate(session, stmt, params.page, params.page_size)
    matching = stmt.with_only_columns(O.id).order_by(None)
    n, est, adv = (await session.execute(select(
        func.count(), func.coalesce(func.sum(O.estimate_total), 0), func.coalesce(func.sum(held), 0))
        .where(O.id.in_(matching)))).one()
    return ([OrderRow(**r) for r in await _rows(session, list(page.items))], page.total,
            OrderSummary(count=int(n), estimate_total=money(est), advance_held=money(adv)))


async def dashboard(session: AsyncSession, limit: int = 50) -> OrderDashboard:
    today = business_today()
    O = ProductOrder
    open_ = and_(O.status.in_(OPEN_STATUSES), await branches.shown(session, O.branch_id))
    n = lambda cond: func.coalesce(func.sum(case((cond, 1), else_=0)), 0)      # noqa: E731
    held = O.advance_received - O.advance_refunded - O.advance_credited - O.advance_applied
    # The Orders cards count New orders; open Repair orders are counted apart (never in both).
    new = and_(open_, O.order_type == NEW)
    rep_ = and_(open_, O.order_type == REPAIR)
    r = (await session.execute(select(
        n(and_(new, _bucket("overdue", today))), n(and_(new, _bucket("today", today))),
        n(and_(new, _bucket("soon", today))), n(and_(new, O.status == ORDERED)),
        n(and_(new, O.status == IN_PROGRESS)), n(and_(new, O.status == READY)), func.coalesce(func.sum(held), 0),
        func.count(), n(rep_), n(and_(rep_, O.status == IN_PROGRESS)), n(new))
        .where(open_))).one()
    rows = list((await session.execute(select(O).where(open_).order_by(O.delivery_date, O.id).limit(limit)))
                .unique().scalars())
    return OrderDashboard(overdue=r[0], due_today=r[1], due_soon=r[2], ordered=r[3], in_progress=r[4], ready=r[5],
                          advances_held=money(r[6]), total_open=r[7], repairs=r[8], repairs_in_progress=r[9],
                          new_open=r[10], rows=[OrderRow(**x) for x in await _rows(session, rows)])


def _receipt_no(order_no: str, n: int) -> str:
    return f"{order_no}/{n}"


async def _money_events(session: AsyncSession, order_id: int) -> list[tuple[ProductOrderPayment, ProductOrderEvent]]:
    return list((await session.execute(
        select(ProductOrderPayment, ProductOrderEvent).join(ProductOrderEvent, ProductOrderPayment.event_id == ProductOrderEvent.id)
        .where(ProductOrderPayment.order_id == order_id)
        .order_by(ProductOrderEvent.event_no, ProductOrderPayment.id))).all())


def _receipt_numbers(rows) -> dict[int, str]:
    """{event id: receipt suffix}: advances are numbered 1, 2, 3 ... in the order received."""
    out: dict[int, int] = {}
    for p, e in rows:
        if p.kind == K_ADVANCE and e.id not in out:
            out[e.id] = len(out) + 1
    return out


async def detail(session: AsyncSession, order_id: int, user: User) -> OrderDetail:
    from app.modules.orders.tagging import acquisition_blocker
    o = await res.load(session, order_id)
    cost = sales.can_view_cost(user)
    (row,) = await _rows(session, [o])
    reserved = list((await session.execute(
        select(ProductOrderPiece, Product).join(Product, ProductOrderPiece.product_id == Product.id)
        .where(ProductOrderPiece.order_id == o.id).order_by(ProductOrderPiece.id))).unique().all())
    events = list((await session.execute(select(ProductOrderEvent).where(ProductOrderEvent.order_id == o.id)
                                         .order_by(ProductOrderEvent.event_no))).scalars())
    pays = await _money_events(session, o.id)
    numbers = _receipt_numbers(pays)
    names = await sales.user_names(session, {o.created_by, *(e.created_by for e in events),
                                             *(r.reserved_by for r, _ in reserved)})
    at = await branches.names(session)
    purities = {p.id: p.label or str(p.value) for p in (await session.execute(
        select(Purity).where(Purity.id.in_([i.purity_id for i in o.items if i.purity_id] or [0])))).scalars()}
    pieces: dict[int, list[OrderPieceOut]] = {}
    count: dict[int, int] = {}
    for r, p in reserved:
        if r.status != RELEASED:
            count[r.order_item_id] = count.get(r.order_item_id, 0) + 1
        pieces.setdefault(r.order_item_id, []).append(OrderPieceOut(
            product_id=p.id, tag_number=p.tag_number, name=p.name or "", status=r.status, source=r.source,
            source_ref=p.receipt_number or "", stock_status=p.status, gross_wt=p.gross_wt, net_wt=p.net_wt,
            sale_price=p.sale_price, reserved_at=r.reserved_at, reserved_by_name=names.get(r.reserved_by, ""),
            ended_at=r.ended_at, end_reason=r.end_reason or "", purchase_value=p.purchase_value if cost else None,
            branch_name=at.get(p.branch_id, "")))
    items = [OrderItemOut(
        **{f: getattr(i, f) for f in ("id", "line_no", "description", "label", "transaction_type", "category_id",
                                      "category_name", "subcategory_id", "subcategory_name", "purity_id", "size",
                                      "qty", "approx_wt", "estimate", "instructions", "is_active")},
        purity_label=purities.get(i.purity_id, ""), reserved_qty=count.get(i.id, 0), pieces=pieces.get(i.id, []))
        for i in o.items if i.is_active or pieces.get(i.id)]

    acqs = list((await session.execute(select(ProductOrderAcquisition).where(ProductOrderAcquisition.order_id == o.id)
                                       .order_by(ProductOrderAcquisition.id))).scalars())
    acq_modes: dict[int, list[ModeAmount]] = {}
    if acqs and cost:
        for a, m, amt in (await session.execute(
                select(ProductOrderAcquisitionPayment.acquisition_id, ProductOrderAcquisitionPayment.mode,
                       ProductOrderAcquisitionPayment.amount)
                .where(ProductOrderAcquisitionPayment.acquisition_id.in_([a.id for a in acqs])))).all():
            acq_modes.setdefault(a, []).append(ModeAmount(mode=m, amount=amt))
    acq_out = []
    for a in acqs:
        blocker = await acquisition_blocker(session, a) if a.status == ACQ_ACTIVE else "Already undone."
        acq_out.append(AcquisitionOut(
            id=a.id, order_item_id=a.order_item_id, acquired_on=a.acquired_on, paid_to=a.paid_to,
            pieces=a.pieces, tags=list(dict.fromkeys(p.tag_number for r, p in reserved if r.acquisition_id == a.id)),
            status=a.status, cancel_reason=a.cancel_reason or "", total_cost=a.total_cost if cost else None,
            payments=acq_modes.get(a.id, []), can_cancel=not blocker, cancel_blocker=blocker,
            gst_bill=await gst_bills.out(session, await gst_bills.of(session, ORDER, a.id)) if cost else None))
    bill = (await session.execute(select(Sale).where(Sale.order_id == o.id))).unique().scalar_one_or_none()
    maker = await session.get(Dealer, o.maker_dealer_id) if o.maker_dealer_id else None
    held = {m: a for m, a in (await billing.advance_by_mode(session, o.id)).items() if a > 0 and m != "Chit"} \
        if o.status in OPEN_STATUSES else {}
    from app.modules.schemes import redemption, transfers
    open_transfers = {e.id for e in await redemption.open_uses(session, redemption.SRC_ORDER, o.id)} \
        if o.status in OPEN_STATUSES else set()
    return OrderDetail(
        **row, customer_address=o.customer_address, employee_id=o.employee_id, maker_dealer_id=o.maker_dealer_id,
        maker_dealer_name=maker.name if maker else "", maker_name=o.maker_name, progress_note=o.progress_note,
        remark=o.remark, has_photo=bool(o.photo_path) and has_file(o.photo_path),
        advance_refunded=money(o.advance_refunded), advance_credited=money(o.advance_credited),
        advance_applied=money(o.advance_applied),
        advance_by_mode=[ModeAmount(mode=m, amount=money(a)) for m, a in held.items()], items=items,
        scheme_held=await transfers.held(session, o.id), item_at=at.get(o.item_branch_id, ""),
        delivered_at=at.get(o.delivery_branch_id, "") if o.status == DELIVERED else "",
        payments=[OrderPaymentOut(id=p.id, event_no=e.event_no, date=e.event_date, kind=p.kind, mode=p.mode,
                                  receipt_no=_receipt_no(o.order_no, numbers[e.id]) if e.id in numbers else "",
                                  amount=p.amount, reference=p.reference or "",
                                  disbursement_entry_id=p.disbursement_entry_id,
                                  returnable=p.kind == K_ADVANCE and p.disbursement_entry_id in open_transfers,
                                  branch_name=at.get(p.branch_id, ""))
                  for p, e in pays],
        acquisitions=acq_out,
        events=[OrderEventOut(event_no=e.event_no, kind=e.kind, date=e.event_date, reason=e.reason or "",
                              details=e.details, actor_name=names.get(e.created_by, ""), created_at=e.created_at,
                              branch_name=at.get(e.branch_id, ""))
                for e in events],
        bill=OrderBillOut(id=row["sale_id"], bill_no=bill.bill_no, bill_date=bill.bill_date, status=bill.status,
                          net_payable=bill.net_payable, amount_due=bill.amount_due) if bill else None,
        cancel_reason=o.cancel_reason or "", cancelled_at=o.cancelled_at,
        created_by_name=names.get(o.created_by, ""), cost_visible=cost)


async def receipt(session: AsyncSession, order_id: int, event_no: int | None = None) -> OrderReceipt:
    """The Order Receipt of one advance (default: the first one, taken with the order)."""
    o = await res.load(session, order_id)
    every = await _money_events(session, o.id)
    rows = [(p, e) for p, e in every if p.kind == K_ADVANCE]
    if event_no is None:
        # Print Receipt with no entry chosen: the latest money event, so the receipt matches where the order
        # stands (its cancellation when cancelled, otherwise the latest advance with the running total).
        last_cancel = (await session.execute(select(ProductOrderEvent.event_no).where(
            ProductOrderEvent.order_id == o.id, ProductOrderEvent.kind == "cancelled")
            .order_by(ProductOrderEvent.event_no.desc()).limit(1))).scalar_one_or_none()
        event_no = last_cancel or rows[-1][1].event_no
    cancel = (await session.execute(select(ProductOrderEvent).where(
        ProductOrderEvent.order_id == o.id, ProductOrderEvent.event_no == event_no,
        ProductOrderEvent.kind == "cancelled"))).scalar_one_or_none()
    if cancel is not None:
        return await _cancel_receipt(session, o, cancel, rows, [p for p, e in every if e.id == cancel.id])
    mine = [(p, e) for p, e in rows if e.event_no == event_no]
    if not mine:
        raise NotFoundError("No advance was received with that entry.")
    ev = mine[0][1]
    total = money(sum((Decimal(p.amount) for p, e in rows if e.event_no <= event_no), _ZERO))
    return OrderReceipt(
        **await _receipt_header(session, o, ev), receipt_no=_receipt_no(o.order_no, _receipt_numbers(rows)[ev.id]),
        receipt_date=ev.event_date,
        payments=[ModeAmount(mode=p.mode, amount=p.amount) for p, _ in mine],
        amount=money(sum((Decimal(p.amount) for p, _ in mine), _ZERO)), advance_total=total,
        balance=money(max(Decimal(o.estimate_total) - total, _ZERO)))


async def _receipt_header(session: AsyncSession, o: ProductOrder, ev: ProductOrderEvent) -> dict:
    """``ev``: what the receipt is for; it carries the address of the branch that took or gave the money."""
    g = (await print_settings.current(session, branch_id=ev.branch_id))[0].general
    items = o.active_items
    purities = {p.id: p.label or str(p.value) for p in (await session.execute(
        select(Purity).where(Purity.id.in_([i.purity_id for i in items if i.purity_id] or [0])))).scalars()}
    return dict(
        order_no=o.order_no, order_type=o.order_type, order_date=o.order_date, delivery_date=o.delivery_date, status=o.status,
        seller=InvoiceSeller(name=g.company_name, address=g.address, gstin=g.gstin), customer_name=o.customer_name,
        customer_mobile=o.customer_mobile, customer_address=o.customer_address, employee_name=o.employee_name,
        remark=o.remark, estimate_total=money(o.estimate_total),
        items=[OrderReceiptItem(
            line_no=n, description=i.label, category=" / ".join(x for x in (i.category_name, i.subcategory_name) if x),
            purity=purities.get(i.purity_id, ""), size=i.size, qty=i.qty, approx_wt=i.approx_wt, estimate=i.estimate,
            instructions=i.instructions) for n, i in enumerate(items, start=1)])


async def _cancel_receipt(session: AsyncSession, o: ProductOrder, ev: ProductOrderEvent, advances, refunds) -> OrderReceipt:
    """What the customer gets when the order is cancelled: the whole advance refunded (by mode) or kept as
    Customer Credit. Like the Order Receipt, not a tax invoice."""
    received = money(sum((Decimal(p.amount) for p, _ in advances), _ZERO))
    details = ev.details or {}
    settlement = details.get("settlement") or ""
    amount = money(Decimal(str(details.get("advance") or "0")))
    return OrderReceipt(
        **await _receipt_header(session, o, ev), receipt_no=f"{o.order_no}/C", receipt_date=ev.event_date,
        payments=[ModeAmount(mode=p.mode, amount=p.amount) for p in refunds], amount=amount, advance_total=received,
        balance=_ZERO, kind="cancellation", settlement=settlement, cancel_reason=ev.reason or "")


async def _not_here(session: AsyncSession, o: ProductOrder, pieces: list[Product]) -> str:
    """An order is delivered where its goods are, with one bill for all of them."""
    names, here = await branches.names(session), await branches.current_id(session)
    if o.order_type == REPAIR:
        try:
            await transfer_guards.repair_item(session, o, "delivered")
        except ConflictError as e:
            return e.message
    away = [f"{p.tag_number}: {'on the way' if p.status == IN_TRANSIT else names.get(p.branch_id, '')}" for p in pieces
            if p.branch_id != here or p.status == IN_TRANSIT]
    return (f"{o.order_no} is delivered where all its pieces are. Not here: {'; '.join(away)}. Bring them together with a Stock "
            "Transfer first, or deliver at that branch.") if away else ""


async def delivery_context(session: AsyncSession, order_id: int, user: User) -> DeliveryContext:
    """What the Add Sale screen shows for this order. Read only: nothing changes until the bill is saved."""
    o = await res.load(session, order_id)
    cost = sales.can_view_cost(user)
    gone = {DELIVERED: f"{o.order_no} is already delivered.", CANCELLED: f"{o.order_no} is cancelled."}
    if o.order_type == REPAIR:
        blocked = "" if o.status == IN_PROGRESS else gone.get(
            o.status, f"{o.order_no} is not started yet: use Start Processing first.")
    else:
        blocked = "" if o.status == READY else gone.get(
            o.status, f"{o.order_no} is not Ready to Deliver: some of its pieces are not tagged yet.")
    rows = list((await session.execute(
        select(ProductOrderPiece, Product).join(Product, ProductOrderPiece.product_id == Product.id)
        .where(ProductOrderPiece.order_id == o.id, ProductOrderPiece.status == RESERVED)
        .order_by(ProductOrderPiece.order_item_id, ProductOrderPiece.id))).unique().all())
    blocked = blocked or await _not_here(session, o, [p for _, p in rows])
    hsn = await hsn_codes.for_pieces(session, [p for _, p in rows])
    items = {i.id: i for i in o.items}
    lines = []
    for r, p in rows:
        i = items[r.order_item_id]
        lines.append(DeliveryLine(
            product_id=p.id, tag_number=p.tag_number, item_name=p.name or "", order_item_id=i.id, item_label=i.label,
            qty=i.qty, category_name=p.category.name if p.category else "",
            subcategory_name=p.subcategory.name if p.subcategory else "", hsn_code=hsn[p.id],
            transaction_type=p.transaction_type,
            purity_label=(p.purity.label or str(p.purity.value)) if p.purity else "", gross_wt=Decimal(p.gross_wt or 0),
            net_wt=Decimal(p.net_wt or 0), sale_price=p.sale_price, estimate=money(Decimal(i.estimate) / i.qty),
            purchase_value=p.purchase_value if cost else None, gst_cost=p.gst_cost if cost else None))
    return DeliveryContext(
        order_id=o.id, order_no=o.order_no, status=o.status, order_type=o.order_type,
        summary=", ".join(f"{i.label} x{i.qty}" if i.qty > 1 else i.label for i in o.active_items),
        blocked=blocked, customer_id=o.customer_id,
        customer_name=o.customer_name, customer_mobile=o.customer_mobile, employee_id=o.employee_id,
        delivery_date=o.delivery_date, estimate_total=money(o.estimate_total), advance_held=money(o.advance_held),
        advance_by_mode=[ModeAmount(mode=m, amount=money(a))
                         for m, a in (await billing.advance_by_mode(session, o.id)).items() if a > 0 and m != "Chit"],
        lines=lines, cost_visible=cost)


async def open_order_of_customer(session: AsyncSession, customer_id: int) -> str | None:
    """An open order of the customer (they cannot be deleted while one stands)."""
    return (await session.execute(select(ProductOrder.order_no).where(
        ProductOrder.customer_id == customer_id, ProductOrder.status.in_(OPEN_STATUSES)).limit(1))).scalar_one_or_none()
