"""What is missing at the end of a transfer (owner 2026-12-28; S1 and S3).

* **Difference of the scales**: every piece arrived and no more grams are missing than the limit. It is accepted with a reason. No
  loss is booked: its cost stays on the purchase line.
* **Loss**: written off with a reason, everything that is left of the line. Its cost is in Profit & Loss once, on that day, at the
  sending branch ("Stock lost in transfer"). GST can never be claimed for it (CGST Act s.17(5)(h)), so its share is given back.
  Pure silver has no rupee value in the ERP: it is lost in grams.
* **Found again**: the write-off is taken back on that day. The goods are then on the way, never in stock, until a branch takes them in.
* **A customer's repair item** is never stock and never a loss of stock. Its line is closed when the customer was compensated, or
  "no compensation" was agreed with a reason. The payment is an ordinary expense ("Customer compensation") of the branch that pays, so
  Day Book, Cash Book and Profit & Loss have it once. When that expense is cancelled, the item is open again. A refund of the advance
  is the order's own refund.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.core.exceptions import ConflictError, ValidationError
from app.modules.expenses import service as expenses
from app.modules.expenses.models import ExpenseCategory, ExpenseSubcategory
from app.modules.expenses.schemas import ExpenseIn, PaymentIn
from app.modules.inventory import costing
from app.modules.inventory import models as inv
from app.modules.inventory.models import Product
from app.modules.itc import cost as gst_cost
from app.modules.itc import gifts as gst_gone
from app.modules.orders import reservations
from app.modules.orders.models import RELEASED, RESERVED, ProductOrder, ProductOrderPiece
from app.modules.purchase_returns import lots
from app.modules.purchases.models import PurchaseItem
from app.modules.sales.models import OldSilverItem
from app.modules.transfers import balances, service
from app.modules.transfers.balances import w3
from app.modules.transfers.models import (
    COMPLETED,
    DIFFERENCE,
    METAL,
    OLD_SILVER,
    ON_THE_WAY,
    PIECE,
    REOPENED,
    REPAIR,
    SETTLED,
    UNTAGGED,
    WRITE_OFF_REVERSED,
    WRITTEN_OFF,
    StockTransferEvent,
    StockTransferLine,
)
from app.modules.transfers.service import Step

COMPENSATION, LOST_ITEM = "Customer compensation", "Lost repair item"
_ZERO = Decimal("0")
E, L = StockTransferEvent, StockTransferLine


async def standing(session: AsyncSession, line_id: int, kinds: tuple[str, ...]) -> list[E]:
    """The steps of these kinds on a line that were not taken back."""
    undone = select(E.reverses_id).where(E.reverses_id.is_not(None))
    return list((await session.execute(select(E).where(E.line_id == line_id, E.kind.in_(kinds), E.id.not_in(undone)).order_by(E.id))).scalars())


async def _purchase_line(s: Step, ln: L) -> PurchaseItem:
    return (await s.session.execute(select(PurchaseItem).where(PurchaseItem.id == ln.purchase_item_id)
                                    .execution_options(populate_existing=True))).unique().scalar_one()


def _lines(s: Step, ids: list[int]) -> list[L]:
    if len(set(ids)) != len(ids):
        raise ValidationError("A line was entered twice.")
    out = [s.line(i) for i in ids]
    for ln in out:
        if not ln.left_pcs and not ln.left_wt:
            raise ConflictError(f"{ln.item_name} {ln.tag_number}: nothing of it is on the way any more. Nothing was saved.")
    return out


def _either_branch(s: Step) -> None:
    if s.here not in (s.t.from_branch_id, s.t.to_branch_id):
        raise ConflictError("Choose the sending or the receiving branch at the top of the page first. Nothing was saved.")


# ------------------------------------------------------------------ the scales
def is_difference(ln: L) -> bool:
    """Every piece arrived, and what is missing is no more than the scales of two branches may differ by."""
    return (ln.kind in (UNTAGGED, METAL) and not ln.left_pcs and _ZERO < ln.left_wt <= service.allowed(ln.sent_wt)
            and w3(ln.received_wt) + w3(ln.returned_wt) > 0)


async def accept_difference(session: AsyncSession, transfer_id: int, body, user, *, key: str | None) -> int:
    async def work(s: Step) -> None:
        _either_branch(s)
        for ln in _lines(s, body.line_ids):
            if not is_difference(ln):
                raise ConflictError(f"{ln.item_name}: {ln.left_wt:.3f} g is missing. Only a difference of up to "
                                    f"{service.allowed(ln.sent_wt):.3f} g, after every piece was counted, can be accepted. Find it, or write "
                                    "it off as lost. Nothing was saved.")
            left = ln.left_wt
            ln.add("difference", 0, left)
            await s.event(DIFFERENCE, ln, weight=left, reason=body.reason)
    return await service.step(session, transfer_id, body, user, what="difference", key=key, settle=True, work=work, states=ON_THE_WAY)


# ------------------------------------------------------------------ lost, and found again
async def write_off(session: AsyncSession, transfer_id: int, body, user, *, key: str | None) -> int:
    async def work(s: Step) -> None:
        _either_branch(s)
        for ln in _lines(s, body.line_ids):
            if ln.kind == REPAIR:
                raise ConflictError(f"{ln.purchase_ref}: the item belongs to the customer, so it is not a loss of stock. Settle it with "
                                    "the customer instead. Nothing was saved.")
            await _lose(s, ln, body.reason)
    return await service.step(session, transfer_id, body, user, what="write_off", key=key, settle=True, work=work, states=ON_THE_WAY)


async def _lose(s: Step, ln: L, reason: str) -> None:
    session, pieces, grams = s.session, ln.left_pcs, ln.left_wt
    cost, discrepancy, seq, line, product = None, None, None, None, None
    if ln.kind == PIECE:
        product = await session.get(Product, ln.product_id, populate_existing=True)
        cost = product.purchase_value
        await service.move_piece(s, ln, inv.IN_TRANSIT, inv.LOST)
        await _release(s, ln)
    elif ln.kind == OLD_SILVER:
        cost = money((await session.execute(select(OldSilverItem.value).where(OldSilverItem.id == ln.old_silver_item_id))).scalar_one())
        await service.move_silver(s, ln, inv.IN_TRANSIT, inv.LOST)
    elif ln.kind == UNTAGGED:
        line = await _purchase_line(s, ln)
        use = (await balances.line_use(session, [line]))[line.id]
        cost, discrepancy, seq = await lots.untagged_cost(session, line, use, pieces, grams)
    ln.add("written_off", pieces, grams)
    await session.flush()
    e = await s.event(WRITTEN_OFF, ln, pieces=pieces, weight=grams, cost_value=cost, cost_discrepancy=discrepancy,
                      seq_after_product_id=seq, reason=reason)
    if line is not None:
        await costing.recalc_line(session, line, actor=s.actor, action="transfer_loss", context={"transfer": service.ref(s.t)})
    if product is not None:
        await gst_cost.lost_piece(session, ln.product_id, e.id, s.actor)
        ids = await gst_cost.documents_of(session, product)
    elif line is not None:
        await gst_cost.lost_untagged(session, line.id, e.id, s.actor)
        ids = await gst_cost.documents_of_purchase(session, line.purchase_id)
    else:
        return
    await gst_gone.gone(session, _about(ln, e.id), ids, f"Lost on the way ({service.ref(s.t)}): {ln.item_name}", s.actor)


def _about(ln: L, event_id: int) -> gst_gone.About:
    return gst_gone.lost(event_id, ln.product_id, f"{ln.item_name} {ln.tag_number}".strip())


async def _release(s: Step, ln: L) -> None:
    """The order it was kept for stays open and asks for another piece."""
    row = (await s.session.execute(select(ProductOrderPiece).where(
        ProductOrderPiece.product_id == ln.product_id, ProductOrderPiece.status == RESERVED))).scalar_one_or_none()
    if row is None:
        return
    order = await reservations.load(s.session, row.order_id)
    why = f"{ln.tag_number} was lost on the way ({service.ref(s.t)})"
    await reservations.end(s.session, order, [row], RELEASED, s.actor, why)
    await reservations.refresh_status(s.session, order)
    await reservations.add_event(s.session, order, "piece_lost", s.actor, reason=why, details={"tag": ln.tag_number})


async def reverse(session: AsyncSession, transfer_id: int, body, user, *, key: str | None) -> int:
    """Something written off, or settled without a payment, is there after all: it is on the way again."""
    async def work(s: Step) -> None:
        _either_branch(s)
        for line_id in dict.fromkeys(body.line_ids):
            ln = s.line(line_id)
            if ln.kind == REPAIR:
                await _reopen(s, ln, body.reason)
                continue
            events = await standing(session, ln.id, (WRITTEN_OFF,))
            if not events:
                raise ConflictError(f"{ln.item_name} {ln.tag_number}: it is not written off. Nothing was saved.")
            await _found(s, ln, events[-1], body.reason)
    return await service.step(session, transfer_id, body, user, what="loss_reversed", key=key, settle=True, work=work,
                              states=(*ON_THE_WAY, COMPLETED))


async def _found(s: Step, ln: L, lost: E, reason: str) -> None:
    session = s.session
    about = _about(ln, lost.id)
    if ln.kind in (PIECE, UNTAGGED):
        await gst_gone.back_again(session, about, reason, s.actor)
    ln.add("written_off", -lost.pieces, -w3(lost.weight))
    if ln.kind == PIECE:
        await service.move_piece(s, ln, inv.LOST, inv.IN_TRANSIT)
    elif ln.kind == OLD_SILVER:
        await service.move_silver(s, ln, inv.LOST, inv.IN_TRANSIT)
    await session.flush()
    await s.event(WRITE_OFF_REVERSED, ln, pieces=lost.pieces, weight=lost.weight, cost_value=lost.cost_value, reverses_id=lost.id,
                  reason=reason)
    if ln.kind == PIECE:
        await gst_cost.found_piece(session, ln.product_id, lost.id, s.actor)
    if ln.purchase_item_id is not None:
        line = await _purchase_line(s, ln)
        if ln.kind == UNTAGGED:
            await gst_cost.found_untagged(session, line.id, lost.id, s.actor)
        await costing.recalc_line(session, line, actor=s.actor, action="transfer_loss_reversed", context={"transfer": service.ref(s.t)})


# ------------------------------------------------------------------ a customer's repair item
async def settle_repair(session: AsyncSession, transfer_id: int, body, user, *, key: str | None) -> int:
    """Closes the line of a lost item. On a line that is closed already: one more payment to the customer."""
    if body.compensation is None and len(body.reason) < 5:
        raise ValidationError("Enter the compensation paid, or the reason why nothing was paid (at least 5 characters).",
                              details={"field": "reason"})

    async def work(s: Step) -> None:
        _either_branch(s)
        ln = s.line(body.line_id)
        if ln.kind != REPAIR:
            raise ValidationError("Only a customer's repair item is settled with a customer.")
        before = await standing(session, ln.id, (SETTLED,))
        if not ln.left_pcs and not before:
            raise ConflictError(f"The item of {ln.purchase_ref} has arrived, so there is nothing to settle. Nothing was saved.")
        if before and body.compensation is None:
            raise ConflictError(f"{ln.purchase_ref} is settled already. Only one more payment can be added. Nothing was saved.")
        expense = None if body.compensation is None else await _pay(s, ln, body.compensation, body.reason)
        pieces, grams = ln.left_pcs, ln.left_wt
        ln.add("written_off", pieces, grams)
        await session.flush()
        await s.event(SETTLED, ln, pieces=pieces, weight=grams, expense_id=None if expense is None else expense.id, reason=body.reason)
        await reservations.add_event(session, await reservations.load(session, ln.order_id), "item_settled", s.actor, reason=body.reason, details={
            "transfer": service.ref(s.t), **({"paid": str(expense.amount), "expense_no": expense.expense_no} if expense is not None else {})})
    return await service.step(session, transfer_id, body, user, what="settle_repair", key=key, settle=True, work=work,
                              states=(*ON_THE_WAY, COMPLETED))


async def _pay(s: Step, ln: L, paid, reason: str):
    order = await s.session.get(ProductOrder, ln.order_id)
    category, sub = await _category(s.session)
    body = ExpenseIn(expense_date=business_today(), category_id=category, subcategory_id=sub, amount=paid.amount,
                     paid_to=order.customer_name[:150],
                     description=f"{order.order_no}: {ln.item_name} lost on the way ({service.ref(s.t)}). {reason}".strip()[:1000],
                     payments=[PaymentIn(mode=paid.mode, amount=paid.amount, reference=paid.reference)])
    return await expenses.add(s.session, body, s.actor, key=f"{s.key[:100]}:compensation", req_hash=s.req_hash)


async def _category(session: AsyncSession) -> tuple[int, int]:
    """The expense category of these payments. It is made when the first one is saved."""
    cat = (await session.execute(select(ExpenseCategory).where(func.lower(ExpenseCategory.name) == COMPENSATION.lower(),
                                                                ExpenseCategory.is_deleted.is_(False)))).scalar_one_or_none()
    if cat is None:
        cat = ExpenseCategory(name=COMPENSATION)
        session.add(cat)
        await session.flush()
    sub = (await session.execute(select(ExpenseSubcategory).where(
        ExpenseSubcategory.category_id == cat.id, func.lower(ExpenseSubcategory.name) == LOST_ITEM.lower(),
        ExpenseSubcategory.is_deleted.is_(False)))).unique().scalar_one_or_none()
    if sub is None:
        sub = ExpenseSubcategory(category_id=cat.id, name=LOST_ITEM)
        session.add(sub)
        await session.flush()
    return cat.id, sub.id


async def _reopen(s: Step, ln: L, reason: str) -> None:
    events = await standing(s.session, ln.id, (SETTLED,))
    if not events:
        raise ConflictError(f"{ln.purchase_ref} is not settled with the customer. Nothing was saved.")
    if any(e.expense_id for e in events):
        raise ConflictError(f"The customer was paid for the item of {ln.purchase_ref}. Cancel that expense first; the item is then open "
                            "again. Nothing was saved.")
    for e in events:
        await _undo_settlement(s, ln, e, reason, open_again=True)


async def _undo_settlement(s: Step, ln: L, e: E, reason: str, *, open_again: bool) -> None:
    if open_again:
        ln.add("written_off", -ln.written_off_pcs, -w3(ln.written_off_wt))
        await s.session.flush()
    await s.event(REOPENED, ln, pieces=ln.left_pcs, weight=ln.left_wt, reverses_id=e.id, reason=reason)
    await reservations.add_event(s.session, await reservations.load(s.session, ln.order_id), "item_reopened" if open_again else
                                 "compensation_cancelled", s.actor, reason=reason, details={"transfer": service.ref(s.t)})


async def expense_cancelled(session: AsyncSession, expense_id: int, reason: str, actor: int) -> None:
    """Called by the cancellation of an expense, in the same save. When it was the only thing the item was settled with, the item is
    open again."""
    row = (await session.execute(select(E.id, E.transfer_id, E.line_id, L.order_id).join(L, E.line_id == L.id)
                                 .where(E.expense_id == expense_id))).first()
    if row is None:
        return
    from app.common.locking import lock_row
    from app.modules.branches import service as branches
    await lock_row(session, ProductOrder, row.order_id)
    await lock_row(session, service.T, row.transfer_id)
    t = await service.load(session, row.transfer_id)
    order = await reservations.load(session, row.order_id)
    no = (await session.execute(select(func.max(E.event_no)).where(E.transfer_id == t.id))).scalar_one() + 1
    s = Step(session, t, actor, await branches.current_id(session), None, "", True, no)
    ln = s.line(row.line_id)
    events = await standing(session, ln.id, (SETTLED,))
    mine = next(e for e in events if e.id == row.id)
    last = len(events) == 1
    if last and order.status not in ("ordered", "in_progress", "ready"):
        raise ConflictError(f"{order.order_no} is {order.status}, so the compensation for its lost item cannot be cancelled. Nothing was saved.")
    await _undo_settlement(s, ln, mine, f"The expense was cancelled: {reason}", open_again=last)
    await service.close(s)
    t.version += 1
    t.updated_by = actor
    await session.flush()


# ------------------------------------------------------------------ Profit & Loss
async def losses(session: AsyncSession, date_from: dt.date, date_to: dt.date, branch_ids) -> list[tuple[dt.date, StockTransferEvent, StockTransferLine, str]]:
    """The write-offs of the period, and those taken back in it, of goods the branches sent."""
    T = service.T
    return [(e.event_date, e, ln, no) for e, ln, no in (await session.execute(
        select(E, L, T.transfer_no).join(L, E.line_id == L.id).join(T, E.transfer_id == T.id)
        .where(E.kind.in_((WRITTEN_OFF, WRITE_OFF_REVERSED)), E.event_date >= date_from, E.event_date <= date_to,
               T.from_branch_id.in_(list(branch_ids))).order_by(E.event_date, E.id))).all()]
