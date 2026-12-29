"""What a transfer means for the records its goods come from. Read under the lock of the purchase or the bill."""
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.inventory.models import IN_TRANSIT, LOST, Product
from app.modules.orders.models import REPAIR, ProductOrder
from app.modules.purchases.models import Purchase
from app.modules.transfers import balances
from app.modules.transfers.models import SETTLED, StockTransferEvent, StockTransferLine

AWAY = (IN_TRANSIT, LOST)                      # old silver that is not in a branch
_FIXED = {"category_id": "Category", "subcategory_id": "Subcategory", "transaction_type": "Transaction Type"}


async def _names(session: AsyncSession) -> dict[int, str]:
    return dict((await session.execute(select(Branch.id, Branch.name))).all())


def _amount(line, qty: int, g: Decimal) -> str:
    return f"{qty} piece(s)" + (f", {g:.3f} g" if balances.weighted(line) else "")


async def purchase_amendment(session: AsyncSession, purchase: Purchase, changes) -> None:
    """A line that was sent keeps its category, like a tagged one, and never becomes less than what left the buying branch."""
    moves = await balances.moved(session, [it.id for it in purchase.items if it.id is not None])
    if not moves:
        return
    for c in changes:
        item = getattr(c, "item", None)
        if item is None or item.id not in moves:
            continue
        if c.change_type == "remove_line":
            raise ConflictError(f"Line {item.line_no} cannot be removed: goods of it were sent to another branch.")
        if c.field in _FIXED:
            raise ConflictError(f"Line {item.line_no}: {_FIXED[c.field]} cannot change, because goods of this line were sent to "
                                "another branch.")
    lines = [it for it in purchase.items if it.id in moves and not it.is_deleted]
    here = await balances.line_use(session, lines, branch_id=purchase.branch_id)
    for ln in lines:
        use = here[ln.id]
        if use.pending_qty < 0 or use.pending_g < 0:
            used_qty, used_g = int(ln.pcs or 0) - use.pending_qty, balances.w3(ln.gross_wt) - use.pending_g
            raise ConflictError(f"Line {ln.line_no} cannot be less than {_amount(ln, used_qty, used_g)}: that much of it is tagged, "
                                "returned, at another branch, on the way or lost.")


async def purchase_cancel(session: AsyncSession, purchase: Purchase) -> None:
    """Only when all its goods are back at the buying branch, with nothing on the way and nothing lost."""
    lines = {it.id: it for it in purchase.items}
    names, where = await _names(session), []
    for line_id, m in (await balances.moved(session, lines)).items():
        ln = lines[line_id]
        uses = {b: (await balances.line_use(session, [ln], branch_id=b))[line_id] for b in m.branch if b != purchase.branch_id}
        where += [f"line {ln.line_no}: {_amount(ln, u.pending_qty, u.pending_g)} at {names[b]}" for b, u in uses.items()
                  if u.pending_qty or u.pending_g]
        for (qty, g), text in ((m.way, "on the way"), (m.lost, "lost")):
            if qty or g:
                where.append(f"line {ln.line_no}: {_amount(ln, qty, g)} {text}")
    for tag, status, branch_id in (await session.execute(select(Product.tag_number, Product.status, Product.branch_id).where(
            Product.purchase_item_id.in_(lines), Product.is_deleted.is_(False)).order_by(Product.id))).all():
        if status in AWAY:
            where.append(f"{tag}: {'on the way' if status == IN_TRANSIT else 'lost'}")
        elif branch_id != purchase.branch_id:
            where.append(f"{tag}: at {names[branch_id]}")
    if where:
        raise ConflictError(f"Purchase {purchase.receipt_no} cannot be cancelled until all its goods are back at "
                            f"{names[purchase.branch_id]}. Not there: {'; '.join(where[:10])}"
                            + (f" and {len(where) - 10} more" if len(where) > 10 else "") + ".")


async def taken_silver(session: AsyncSession, sale) -> list[str]:
    """Why old silver taken on a bill cannot be given back at the bill's branch."""
    names, out = None, []
    for x in sale.old_silver:
        if x.own_product or (x.status not in AWAY and x.branch_id == sale.branch_id):
            continue
        names = names or await _names(session)
        what = "is on the way to another branch" if x.status == IN_TRANSIT else (
            "was lost on the way to another branch" if x.status == LOST else f"is at {names[x.branch_id]}")
        out.append(f"Old silver of this bill ({x.gross_wt:.3f} g) {what}, so it cannot be given back here.")
    return out


async def repair_item(session: AsyncSession, order: ProductOrder, act: str, *, settled_too: bool = False) -> None:
    """The customer gets the item back where it is, so the work is done in that branch. ``settled_too``: also when it was lost and settled with the customer."""
    if order.order_type != REPAIR or order.item_branch_id == await branches.current_id(session):
        return
    if order.item_branch_id is not None:
        at = (await _names(session))[order.item_branch_id]
        where = f"is at {at}. Choose {at} at the top of the page, or bring the item here with a Stock Transfer first"
    else:
        E, L = StockTransferEvent, StockTransferLine
        undone = select(E.reverses_id).where(E.reverses_id.is_not(None))
        settled = (await session.execute(select(E.id).join(L, E.line_id == L.id).where(
            L.order_id == order.id, E.kind == SETTLED, E.id.not_in(undone)).limit(1))).first()
        if settled and settled_too:
            return
        where = ("was lost and settled with the customer. Cancel the order instead" if settled else
                 "is on the way between two branches. Receive it first, or settle it with the customer if it is lost")
    raise ConflictError(f"{order.order_no} cannot be {act}: the customer's item {where}. Nothing was saved.")
