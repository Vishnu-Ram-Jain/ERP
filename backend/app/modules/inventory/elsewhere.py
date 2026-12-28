"""Stock enquiry (ERP-DEV-099): which pieces other branches have, without cost, dealer or purchase.

Permission ``stock:other_branches``. It covers every branch of the shop, also those that are not the person's; a piece of one of
them cannot be opened or sold here, only brought here with a Stock Transfer.
"""
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.list_query import ListParams, apply_list_query, ilike
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.inventory.models import IN_TRANSIT, Product
from app.modules.inventory.service import STATUS_IN_STOCK
from app.modules.orders.models import RESERVED, ProductOrderPiece
from app.modules.product_categories.models import ProductCategory
from app.modules.product_subcategories.models import ProductSubcategory

AVAILABLE, KEPT, ON_THE_WAY = "available", "reserved", "in_transit"


class OtherStockRow(BaseModel):
    id: int
    tag_number: str
    name: str
    category: str
    subcategory: str
    purity: str
    pcs: int
    gross_wt: Decimal
    net_wt: Decimal
    branch_name: str
    availability: str              # available / reserved (for an order) / in_transit


class PagedOtherStock(BaseModel):
    items: list[OtherStockRow]
    total: int
    page: int
    page_size: int


async def find(session: AsyncSession, params: ListParams) -> PagedOtherStock:
    """In stock or on the way, in the branches that are not shown now, by tag or item."""
    kept = exists().where(ProductOrderPiece.product_id == Product.id, ProductOrderPiece.status == RESERVED)
    state = case((Product.status == IN_TRANSIT, ON_THE_WAY), (kept, KEPT), else_=AVAILABLE)
    stmt = (select(Product, Branch.name.label("at"), state.label("state")).join(Branch, Product.branch_id == Branch.id)
            .outerjoin(ProductCategory, Product.category_id == ProductCategory.id)
            .outerjoin(ProductSubcategory, Product.subcategory_id == ProductSubcategory.id)
            .where(Product.is_deleted.is_(False), Product.status.in_((STATUS_IN_STOCK, IN_TRANSIT)),
                   Product.tag_number.not_like("\\_\\_pending\\_\\_%", escape="\\"), Product.branch_id.not_in(await branches.seen(session)),
                   or_(*(ilike(c, params.search) for c in (Product.tag_number, Product.name, ProductCategory.name, ProductSubcategory.name)))))
    stmt = apply_list_query(
        stmt, {"tag_number": Product.tag_number, "name": Product.name, "category": ProductCategory.name,
               "subcategory": ProductSubcategory.name, "gross_wt": Product.gross_wt, "net_wt": Product.net_wt, "pcs": Product.pcs,
               "branch_name": Branch.name, "availability": state},
        params.model_copy(update={"search": None}), default_sort=Branch.name, tiebreak=Product.id)
    total = await session.scalar(select(func.count()).select_from(stmt.with_only_columns(Product.id).order_by(None).subquery()))
    rows = (await session.execute(stmt.limit(params.page_size).offset((params.page - 1) * params.page_size))).unique().all()
    return PagedOtherStock(total=total, page=params.page, page_size=params.page_size, items=[OtherStockRow(
        id=p.id, tag_number=p.tag_number, name=p.name or "", category=p.category.name if p.category else "",
        subcategory=p.subcategory.name if p.subcategory else "",
        purity=(p.purity.label or str(p.purity.value)) if p.purity else "", pcs=p.pcs or 0, gross_wt=p.gross_wt or 0,
        net_wt=p.net_wt or 0, branch_name=at, availability=s) for p, at, s in rows])
