"""The branches that work with an order (docs/INSTANCES_AND_BRANCHES.md §7).

An order belongs to the branch that booked it: it is changed, tagged and counted there. A branch that holds goods of it (a
reserved piece, or the customer's item of a repair), took or gave money on it, or delivered it opens it too: it takes an advance,
delivers it or cancels it. The bill, the goods and the money are then that branch's.
"""
from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.branches import service as branches
from app.modules.inventory.models import IN_TRANSIT, Product
from app.modules.orders.models import RESERVED, ProductOrder, ProductOrderPayment, ProductOrderPiece


def works_there(branch_ids) -> ColumnElement[bool]:
    """Orders with goods or money in these branches, or delivered there."""
    held = select(ProductOrderPiece.order_id).join(Product, ProductOrderPiece.product_id == Product.id).where(
        ProductOrderPiece.status == RESERVED, Product.branch_id.in_(branch_ids), Product.status != IN_TRANSIT)
    paid = select(ProductOrderPayment.order_id).where(ProductOrderPayment.branch_id.in_(branch_ids))
    return or_(ProductOrder.id.in_(paid), ProductOrder.item_branch_id.in_(branch_ids), ProductOrder.delivery_branch_id.in_(branch_ids), ProductOrder.id.in_(held))


def at(branch_ids) -> ColumnElement[bool]:
    return or_(ProductOrder.branch_id.in_(branch_ids), works_there(branch_ids))


async def known(session: AsyncSession, order: ProductOrder | None) -> ProductOrder | None:
    """``order``, or None when neither it nor its goods are in a branch of the person."""
    return order if order is not None and await opened(session, [order.id]) else None


async def opened(session: AsyncSession, ids) -> set[int]:
    """Those of ``ids`` the person may open."""
    ids = [i for i in ids if i]
    return set((await session.execute(select(ProductOrder.id).where(
        ProductOrder.id.in_(ids), at(await branches.own(session))))).scalars()) if ids else set()
