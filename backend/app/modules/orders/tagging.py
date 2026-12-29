"""Tagging by Order ID (owner-approved 2026-12-21): pieces acquired directly for a Product Order.

The Tagging screen finds In Progress orders in the same search box as Purchase IDs. A piece bought
just for an order needs no purchase: tagging it records what it cost (without GST) and who was paid,
in one transaction with the new pieces, their reservation and the order's stage.

* The cost entered for a piece is its Purchase Value. The payments add up exactly to the pieces'
  cost, plus the GST and round-off of the supplier's GST bill when one is entered. That money is in the Day Book once, as money out against the Order ID; it is not an expense,
  not a purchase, and posts nothing to a dealer's ledger. It is paid now: something still owed to a
  dealer, or needing a purchase document, is recorded as a purchase and tagged from it.
* The piece keeps the order item it was acquired for (``products.order_item_id``) for ever, as its
  source. Its reservation is separate and may end.
* The checks are those of the Tagging screen: classification, weight, Sale MC / Sale Value.

``undo`` corrects an entry made by mistake: every piece of it is voided and its payment stops
counting (like a cancelled expense).

Pieces tagged from a purchase FOR an order go through ``inventory.tagging`` (``order_item_id`` on the
request); that purchase already carries their cost and payment.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.list_query import ilike
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import Ref, raise_field_errors, validate_references
from app.core.exceptions import AppError, ConflictError, NotFoundError, ValidationError
from app.modules.branches import service as branches
from app.modules.dealers.models import Dealer
from app.modules.inventory import charges, numbering
from app.modules.inventory import service as inventory
from app.modules.inventory.charges import w3
from app.modules.inventory.models import Product
from app.modules.inventory.schemas import TaggedItemOut
from app.modules.inventory.tagging import _classification
from app.modules.itc import bills, register
from app.modules.itc import cost as gst_cost
from app.modules.itc.models import ORDER
from app.modules.lookups.models import LookupCategory, LookupItem
from app.modules.metal_rates.models import Purity
from app.modules.orders import reservations as res
from app.modules.orders import service
from app.modules.orders.models import (
    ACQ_ACTIVE, ACQ_CANCELLED, IN_PROGRESS, PIECE, RELEASED, RESERVED, SRC_ORDER, ProductOrder,
    ProductOrderAcquisition, ProductOrderAcquisitionPayment, ProductOrderEvent, ProductOrderItem, ProductOrderPiece,
)
from app.modules.orders.schemas import OrderSuggestion, OrderTagRequest, OrderTagResult, OrderTagStatus, ReasonIn
from app.modules.product_types.models import ProductType
from app.modules.sales import service as sales
from app.rbac.models import User

_ZERO = Decimal("0")
KIND = "tagged"
SUGGEST_LIMIT = 10


async def suggestions(session: AsyncSession, q: str, limit: int = SUGGEST_LIMIT) -> list[OrderSuggestion]:
    """In Progress orders (the only ones that can be tagged) whose Order ID contains ``q``."""
    q = q.strip()
    if len(q) < 3:
        return []
    need = (select(ProductOrderItem.order_id, func.sum(ProductOrderItem.qty).label("n"))
            .where(ProductOrderItem.is_active.is_(True)).group_by(ProductOrderItem.order_id).subquery())
    have = (select(ProductOrderPiece.order_id, func.count().label("n"))
            .where(ProductOrderPiece.status == RESERVED).group_by(ProductOrderPiece.order_id).subquery())
    rows = (await session.execute(
        select(ProductOrder, need.c.n, func.coalesce(have.c.n, 0)).join(need, need.c.order_id == ProductOrder.id)
        .outerjoin(have, have.c.order_id == ProductOrder.id)
        .where(ProductOrder.status == IN_PROGRESS, await branches.shown(session, ProductOrder.branch_id), or_(ilike(ProductOrder.order_no, q)))
        .order_by(ProductOrder.delivery_date, ProductOrder.id).limit(min(max(limit, 1), SUGGEST_LIMIT)))).unique().all()
    return [OrderSuggestion(order_no=o.order_no, customer_name=o.customer_name, delivery_date=o.delivery_date,
                            pending_qty=int(n) - int(h)) for o, n, h in rows]


async def id_of(session: AsyncSession, order_no: str) -> int:
    oid = (await session.execute(select(ProductOrder.id).where(
        func.upper(ProductOrder.order_no) == order_no.strip().upper(),
        ProductOrder.branch_id.in_(await branches.own(session))))).scalar_one_or_none()
    if oid is None:
        raise NotFoundError(f"No Product Order found for Order ID '{order_no.strip()}'")
    return oid


# ------------------------------------------------------------------ tag
async def _replay(session: AsyncSession, key: str, req_hash: str, actor: int, req: OrderTagRequest) -> OrderTagResult | None:
    """The recorded result of this key. The refusals carry the same ``details`` as purchase tagging,
    so the screen's recovery works the same way."""
    ev = (await session.execute(select(ProductOrderEvent).where(ProductOrderEvent.idempotency_key == key)
                                .execution_options(populate_existing=True))).scalar_one_or_none()
    if ev is None:
        return None
    if ev.created_by == actor and ev.request_hash == req_hash and isinstance(ev.response, dict):
        return OrderTagResult.model_validate(ev.response)
    same = ev.created_by == actor and ev.kind == KIND and isinstance(ev.response, dict) \
        and ev.response.get("order_no", "").upper() == req.order_no.upper() \
        and ev.response.get("order_item_id") == req.order_item_id
    if same:
        raise sales.IdempotencyConflictError(
            "This request key was already used for a different version of this tagging, which is recorded. Nothing new "
            "was tagged.", details={"tagging_performed": False, "resolution": "recorded_for_this_line",
                                    "recorded": ev.response})
    raise sales.IdempotencyConflictError(
        "This request key belongs to a different operation. Nothing was tagged by this request.",
        details={"tagging_performed": False, "resolution": "not_this_operation"})


async def tag(session: AsyncSession, req: OrderTagRequest, actor: User, branch_id: int, *,
              idempotency_key: str | None) -> tuple[OrderTagResult, bool]:
    key = sales.check_key(idempotency_key)
    req_hash = service._hash(KIND, None, req)
    if (done := await _replay(session, key, req_hash, actor.id, req)) is not None:
        return done, True
    order_id = await id_of(session, req.order_no)
    checked = False
    try:
        order = await res.locked(session, order_id)
        done = await _replay(session, key, req_hash, actor.id, req)
        if done is not None:
            await service.undo_all(session, actor)
            return done, True
        checked = True
        result = await _tag(session, order, req, actor.id, branch_id, key, req_hash)
        await session.commit()
        return result, False
    except sales.IdempotencyConflictError:
        await session.rollback()
        raise
    except AppError as e:
        # As in inventory.tagging: proof, for a client retrying, that this key tagged nothing.
        await session.rollback()
        if checked:
            e.details = {**(e.details or {}), "idempotency_checked": True}
        raise
    except IntegrityError:
        await service.undo_all(session, actor)
        if (done := await _replay(session, key, req_hash, actor.id, req)) is not None:
            return done, True
        raise


async def _tag(session: AsyncSession, order: ProductOrder, req: OrderTagRequest, actor: int, branch_id: int, key: str,
               req_hash: str) -> OrderTagResult:
    if order.branch_id != branch_id:
        name = await branches.elsewhere(session, order.branch_id)
        raise ConflictError(f"{order.order_no} belongs to {name}. Choose {name} at the top of the page to tag it. Nothing was tagged.")
    by_piece = req.transaction_type == PIECE
    errors: dict[str, str] = {}
    if by_piece:
        if req.items or not req.quantity:
            raise ValidationError("Enter how many pieces to tag (without weight details).")
        if req.sale_price is None or req.sale_price <= 0:
            errors["sale_price"] = "Enter the Sale Piece Price of these pieces (greater than 0)."
        if req.unit_cost is None or req.unit_cost <= 0:
            errors["unit_cost"] = "Enter what one piece cost, without GST (greater than 0)."
        costs = [money(req.unit_cost or 0)] * req.quantity
        entries = [(req.category_id, req.subcategory_id, req.section_id)] * req.quantity
    else:
        if req.quantity is not None or not req.items:
            raise ValidationError("Enter the weight details of each piece to tag.")
        if req.purity_id is None:
            errors["purity_id"] = "Choose the purity."
        costs = [money(i.cost) for i in req.items]
        entries = [(i.category_id, i.subcategory_id, i.section_id) for i in req.items]
        if any(w3(i.gross_wt) <= 0 for i in req.items):
            errors["items"] = "Each piece needs a Gross Weight greater than 0."
    count = len(costs)
    item = await res.check_taggable(session, order, req.order_item_id, count)
    await validate_references(session, [
        Ref("inward_type_id", "Inward Type", LookupItem, req.inward_type_id, LookupCategory.INWARD_TYPE),
        Ref("dealer_id", "Dealer", Dealer, req.dealer_id), Ref("purity_id", "Purity", Purity, req.purity_id)])

    # Who was paid and how: exactly the cost of the pieces.
    dealer = await session.get(Dealer, req.dealer_id) if req.dealer_id else None
    paid_to = req.paid_to or (dealer.name if dealer else "")
    if not paid_to:
        errors["paid_to"] = "Enter who was paid for the piece(s)."
    total = money(sum(costs, _ZERO))
    paid = service._payments(req.payments, errors)
    due, what = total, "the pieces' cost"
    if (bill := req.gst_bill) is not None:
        if bill.reverse_charge_case:
            errors["gst_bill.reverse_charge_case"] = "Reverse charge is entered on an expense, not on goods."
        if bill.taxable != total:
            errors["gst_bill.taxable"] = f"The taxable value must be the pieces' cost ({total:,.2f})."
        due, what = total + bill.tax.total + bill.round_off, "the pieces' cost with GST"
    if paid != due and not errors:
        errors["payments"] = f"The payments ({paid:,.2f}) must add up exactly to {what} ({due:,.2f})."
    raise_field_errors(errors, "Cannot tag: ")

    # Same classification rule as the purchase flow; the order item is the default.
    defaults = type("Line", (), {"category_id": item.category_id, "subcategory_id": item.subcategory_id,
                                 "section_id": None})()
    classes = [await _classification(session, defaults, ids, f"Piece {n}: " if count > 1 and not by_piece else "")
               for n, ids in enumerate(entries, start=1)]
    purity = await session.get(Purity, req.purity_id) if not by_piece else None
    for cat, _, _ in classes:
        if not cat.product_type_id:
            raise ValidationError(f"Category '{cat.name}' has no Product Type, so its pieces cannot be tagged.")
        if purity is not None and purity.product_type_id != cat.product_type_id:
            raise ValidationError(f"The chosen purity is not one of Category '{cat.name}'.",
                                  details={"field_errors": {"purity_id": f"Not a purity of '{cat.name}'."}})

    # Claims the key with this transaction. Its details carry no cost.
    ev = await res.add_event(session, order, KIND, actor, key=key, req_hash=req_hash, details={"item": item.label})
    acq = ProductOrderAcquisition(order_id=order.id, order_item_id=item.id, event_id=ev.id, acquired_on=business_today(),
                                  paid_to=paid_to, dealer_id=req.dealer_id, pieces=count, total_cost=total,
                                  status=ACQ_ACTIVE, created_by=actor)
    session.add(acq)
    await session.flush()
    for p in req.payments:
        session.add(ProductOrderAcquisitionPayment(acquisition_id=acq.id, mode=p.mode, amount=p.amount,
                                                   reference=p.reference))
    if bill is not None:
        saved = await bills.save(session, ORDER, acq.id, order.order_no, acq.acquired_on, bill, actor, total=paid,
                                 paid_on=acq.acquired_on)

    # The shop-wide Tag Number counter last; a rollback gives the numbers back.
    tags = await numbering.allocate(session, count)
    created: list[Product] = []
    for n, (tag_no, cost, (cat, sub, sec)) in enumerate(zip(tags, costs, classes, strict=True)):
        common = dict(
            branch_id=branch_id, created_by=actor, updated_by=actor, tag_number=tag_no, receipt_number=order.order_no,
            purchase_item_id=None, order_item_id=item.id, transaction_type=req.transaction_type,
            inward_date=acq.acquired_on, name=sub.name or cat.name or "Item", product_type_id=cat.product_type_id,
            category_id=cat.id, subcategory_id=sub.id, section_id=sec.id, floor_id=sec.floor_id,
            inward_type_id=req.inward_type_id, dealer_id=None, purchase_order_number="", purchase_value=cost,
            pcs=1, less_wt=_ZERO, mc=_ZERO, net_mc=_ZERO, wastage=_ZERO, hm_charge=_ZERO, hm_tax_pct=_ZERO,
            hm_with_tax=_ZERO, huid="", rfid_tag_number="", is_stone_product=False, stone_wt=_ZERO, stone_cost=_ZERO,
            product_video="", status=inventory.STATUS_IN_STOCK, specifications=[], additional_charges=[])
        if by_piece:
            # Its cost is the Purchase Value only (sale:view_cost), so no Piece Rate is stored.
            p = Product(**common, purity_id=None, pcs_rate=_ZERO, sale_price=money(req.sale_price), gross_wt=_ZERO,
                        net_wt=_ZERO, pure_wt=_ZERO, avail_wt=_ZERO, mc_type="/pcs", sale_mc_type="/pcs",
                        wastage_type="/pcs", sale_wastage=_ZERO, sale_wastage_type="/pcs", total_amount=_ZERO)
        else:
            it = req.items[n]
            gross = w3(it.gross_wt)
            pv = Decimal(purity.value)
            ptype = await session.get(ProductType, cat.product_type_id)
            sale_mc, sale_mc_type = money(it.sale_mc), it.sale_mc_type or it.mc_type
            wst, wst_type = charges.default_sale_wastage(ptype.name if ptype else None, pv, _ZERO, "%")
            sale_value = money(it.sale_price if it.sale_price is not None else it.piece_rate)
            p = Product(**common, purity_id=purity.id, purchase_rate=_ZERO, pcs_rate=_ZERO, sale_price=sale_value,
                        gross_wt=gross, net_wt=gross, pure_wt=w3(gross * pv / 100), avail_wt=gross, mc_type="/gm",
                        sale_mc=sale_mc, sale_mc_type=sale_mc_type,
                        net_sale_mc=charges.sale_mc_amount(sale_mc, sale_mc_type, gross), wastage_type="%",
                        sale_wastage=w3(wst if it.sale_wastage is None else it.sale_wastage),
                        sale_wastage_type=it.sale_wastage_type or wst_type, total_amount=sale_value)
        session.add(p)
        await session.flush()
        created.append(p)
    await res.claim(session, order, item, created, SRC_ORDER, actor, acquisition_id=acq.id)
    if bill is not None:
        await session.flush()
        await gst_cost.regroup(session, await register.of(session, "supplier_bill_id", saved.id), actor)
    await res.refresh_status(session, order)
    have = (await res.reserved_counts(session, order.id)).get(item.id, 0)
    result = OrderTagResult(created=[TaggedItemOut.model_validate(p) for p in created], order_id=order.id,
                            order_no=order.order_no, order_item_id=item.id, order_status=order.status,
                            reserved_qty=have, qty=item.qty)
    ev.response = result.model_dump(mode="json")
    ev.details = {"item": item.label, "tags": [p.tag_number for p in created], "source": SRC_ORDER,
                  "order_status": order.status}
    await record_audit(session, actor_user_id=actor, action="tag", entity_type=res.ENTITY, entity_id=order.id, after={
        "order_no": order.order_no, "order_item_id": item.id, "acquisition_id": acq.id, "paid_to": paid_to,
        "tags": [p.tag_number for p in created], "purchase_values": [str(c) for c in costs],
        "payments": service._modes(req.payments)})
    return result


async def request_status(session: AsyncSession, key: str, actor: int) -> OrderTagStatus:
    """The caller's own completed order tagging under this key (404: nothing recorded)."""
    key = sales.check_key(key)
    ev = (await session.execute(select(ProductOrderEvent).where(ProductOrderEvent.idempotency_key == key))).scalar_one_or_none()
    if ev is None or ev.created_by != actor or ev.kind != KIND or not isinstance(ev.response, dict) \
            or "created" not in ev.response:
        raise NotFoundError("No completed tagging is recorded under this request key for you.",
                            details={"recorded": False})
    result = OrderTagResult.model_validate(ev.response)
    return OrderTagStatus(order_no=result.order_no, order_item_id=result.order_item_id, recorded_at=ev.created_at,
                          result=result)


# ------------------------------------------------------------------ undo a mistaken entry
async def _pieces_of(session: AsyncSession, acquisition_id: int) -> list[Product]:
    return list((await session.execute(
        select(Product).where(Product.id.in_(select(ProductOrderPiece.product_id).where(
            ProductOrderPiece.acquisition_id == acquisition_id)))
        .order_by(Product.id).execution_options(populate_existing=True))).unique().scalars())


async def acquisition_blocker(session: AsyncSession, acq: ProductOrderAcquisition) -> str:
    """Why the entry cannot be undone, or ""."""
    pieces = await _pieces_of(session, acq.id)
    gone = [p.tag_number for p in pieces if p.status != inventory.STATUS_IN_STOCK or p.is_deleted]
    if gone:
        return f"{', '.join(gone)} is no longer in stock."
    held = await res.reserved_for(session, [p.id for p in pieces])
    other = sorted({no for oid, no in held.values() if oid != acq.order_id})
    return f"A piece of it is reserved for {', '.join(other)}." if other else ""


async def undo(session: AsyncSession, order_id: int, acquisition_id: int, body: ReasonIn, actor: User, *,
               idempotency_key: str | None) -> int:
    """Correct a tagging entered by mistake: its pieces are voided (Tag Numbers never reused) and its
    payment no longer counts. All its pieces together, so cost and payment always agree."""
    async def work(order: ProductOrder, key: str, req_hash: str) -> None:
        acq = await session.get(ProductOrderAcquisition, acquisition_id, populate_existing=True)
        if acq is None or acq.order_id != order.id:
            raise NotFoundError("That tagging entry is not on this order.")
        if acq.status != ACQ_ACTIVE:
            raise ConflictError("That tagging entry was already undone.")
        for p in await _pieces_of(session, acq.id):
            await lock_row(session, Product, p.id)
        blocker = await acquisition_blocker(session, acq)
        if blocker:
            raise ConflictError(f"This tagging cannot be undone: {blocker}")
        pieces = await _pieces_of(session, acq.id)
        mine = {p.id for p in pieces}
        await res.end(session, order, [r for r in await res.active_pieces(session, order.id) if r.product_id in mine],
                      RELEASED, actor.id, f"Tagging undone: {body.reason}")
        now = dt.datetime.now(dt.timezone.utc)
        for p in pieces:
            inventory.mark_voided(p, actor.id, body.reason, now)
            await record_audit(session, actor_user_id=actor.id, action="void", entity_type="product", entity_id=p.id,
                               before={"status": inventory.STATUS_IN_STOCK, "tag": p.tag_number},
                               after={"status": p.status, "reason": body.reason, "order_no": order.order_no})
        acq.status, acq.cancelled_at, acq.cancelled_by, acq.cancel_reason = ACQ_CANCELLED, now, actor.id, body.reason
        await session.flush()
        if (bill := await bills.of(session, ORDER, acq.id)) is not None:
            await bills.cancel(session, bill, order.order_no, acq.acquired_on, actor.id, body.reason)
        await res.refresh_status(session, order)
        await res.add_event(session, order, "tagging_undone", actor.id, key=key, req_hash=req_hash, reason=body.reason,
                            details={"tags": [p.tag_number for p in pieces], "acquisition_id": acq.id,
                                     "order_status": order.status})
    return await service._write(session, order_id, f"tagging_undone:{acquisition_id}", body, actor,
                                idempotency_key, work)
